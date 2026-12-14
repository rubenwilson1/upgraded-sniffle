import threading, os, json
import numpy as np,soundfile as sf,pathlib,sys,time
from PySide6.QtWidgets import QApplication,QListWidgetItem
from PySide6.QtCore import QTimer,Qt
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[2]))
import main_app as m
from stream_encoder import encoder_manager
from server import integrated_server
mode,seconds,d=sys.argv[1:]; settings=tuple(map(float,seconds.split(","))); ins,outs,ovs=(settings*3 if len(settings)==1 else settings); d=pathlib.Path(d); fs=44100
from scipy.signal import butter,sosfilt
# Two pre-rendered, musically structured synthetic clippings. Spectrally separated bands
# allow independent measurement after they enter the same real application mix.
T=np.arange(fs*11)/fs
for i in range(2):
 grid=(.5,.375)[i]; beat=np.floor(T/grid).astype(int); ph=T%grid
 if i==0:
  roots=np.array([110,130.81,146.83,98])[beat//4%4]
  note=roots*np.array([1,1,2,1.5,1,2,1.5,1])[beat%8]
  chord=sum(np.sin(2*np.pi*np.cumsum(roots*k)/fs) for k in (1,1.19,1.5,2))*.09
  bass=np.sin(2*np.pi*np.cumsum(note)/fs)*np.exp(-ph*3)*.40
  kick=np.sin(2*np.pi*(40*ph+10*(1-np.exp(-30*ph))))*np.exp(-ph*27)*.33
  x=sosfilt(butter(10,330,btype='low',fs=fs,output='sos'), chord+bass+kick)
 else:
  note=np.array([932.33,1046.50,1174.66,1396.91,1046.50,1567.98,1244.51,932.33])[beat%8]
  lead=sum(np.sin(2*np.pi*np.cumsum(note*k)/fs)/k for k in (1,2,3))*.36*np.exp(-ph*4.0)
  cym=np.random.default_rng(55).normal(0,.2,len(T))*np.exp(-ph*50)
  x=sosfilt(butter(10,750,btype='high',fs=fs,output='sos'), lead+cym)
 x*=.27/np.max(np.abs(x))
 sf.write(d/f'{i}.wav',np.column_stack([x,x]),fs,subtype='PCM_16')
import player
original_timeline=player.DeckTimeline
trial=os.environ.get('TEST_RESERVE')
if trial is not None:
 player.DeckTimeline=lambda rate,total,paced,reserve,stop: original_timeline(rate,total,paced,float(trial),stop)
if os.environ.get('TEST_BASELINE') == '1':
 play_track=player.AudioPlayerDeck.play_track
 def without_gate(self,*args,**kwargs):
  kwargs.pop('earliest_pcm_at',None)
  return play_track(self,*args,**kwargs)
 player.AudioPlayerDeck.play_track=without_gate
delay=float(os.environ.get('FIRST_OPEN_DELAY','0'))
old_sf=player.sf.SoundFile
opens=[]
def open_media(path,*args,**kwargs):
 if str(path) == str(d/'1.wav') and '_run' in threading.current_thread().name and delay and not opens:
  opens.append(time.monotonic()); time.sleep(delay)
 return old_sf(path,*args,**kwargs)
player.sf.SoundFile=open_media
a=QApplication([]); w=m.RadioAutomationMainWindow();e=w.audio_engine; bus=e.master_bus
m.accessibility.speak_player=lambda *a,**k: None
m.accessibility.speak=lambda *a,**k: None
e.fade_settings.update(enabled=True,curve='power',**{'in':ins,'out':outs,'overlap':ovs},trim_silence=False)
e.time_announcement_enabled=False;e.scheduler_paused=True
w._hourly_due_soon=lambda *_:False; w._event_due_soon=lambda *_:False
w.list_tracks.clear();w.deck_sintonias_list.clear()
for i in range(2):
 p=str(d/f'{i}.wav')
 w.list_tracks.add_track_path(p)
 item=QListWidgetItem(p);item.setData(Qt.UserRole,p);w.deck_sintonias_list.addItem(item)
first={}; counts={}; recorded={}; base=time.monotonic()
bus_original=bus.submit_audio
def submit(key, audio, rate, **kw):
 k=str(key); off=counts.get(k,0); counts[k]=off+len(audio)
 if off==0: first[k]=round((time.monotonic()-base)*1000,2)
 target=round((11-outs)*rate)
 if off<=target<off+len(audio) and k not in recorded:
  recorded[k]=round((time.monotonic()-base)*1000,2)
 return bus_original(key,audio,rate,**kw)
bus.submit_audio=submit
slot=w._transition_ready
bridge=e.signal_bridge
bridge.transition_ready.disconnect(slot)
q=[]
def note(*args):
 q.append((args,round((time.monotonic()-base)*1000,2)))
 return slot(*args)
bridge.transition_ready.connect(note)
chunks=[]
class Sink:
 _op_lock=threading.RLock();id='capture';name='capture';is_connected=True;processed=True;volume=100;auto_connect=False;send_metadata=False
 def send_audio(self,x,*aa,**kw):chunks.append(x[:,0].copy())
 def disconnect(self,*aa,**kw):pass
w.audio_engine.system_settings["development_updates"]=False;s=Sink(); encoder_manager.encoders=[s];encoder_manager.send_audio=lambda wet,**kw: s.send_audio(wet)
def play():
 if mode=='Principal': w.list_tracks.setCurrentRow(0); w._play_deck(1)
 else:w.deck_sintonias_list.setCurrentRow(0);w._play_sintonias(manual=True)
QTimer.singleShot(300,play)
QTimer.singleShot(13500,a.quit); a.exec();print('rate',bus.sample_rate,'blocks',len(chunks),flush=True)
x=np.concatenate(chunks); sr=bus.sample_rate; frame=sr//20; x=x[:len(x)//frame*frame]
sf.write(d/'mixed.wav',x,sr,subtype='PCM_16')
def measure(x):
 return np.array([np.mean(sosfilt(butter(8,edge,btype=which,fs=sr,output='sos'),x).reshape(-1,frame)**2,axis=-1)**.5 for (edge,which) in ((340,'low'),(735,'high'))])
a1,b1=measure(x)
span=np.arange(len(a1))*50
for th in (.1,.25,.5):
 ids_a=np.flatnonzero(a1>th*a1.max()); ids_b=np.flatnonzero(b1>th*b1.max()); assert len(ids_a) and len(ids_b)
 firstb=ids_b[0]; candidates=ids_a[ids_a < min(firstb+124,300)]; lasta=candidates[-1]; coexist=int(np.sum((a1[firstb:lasta+1]>th*a1.max()) & (b1[firstb:lasta+1]>th*b1.max())))*50 if lasta>=firstb else 0
 print(mode,seconds,th,{'in_ms':int(firstb*50),'out_ms':int(lasta*50),'simultaneous_ms':coexist,'gap_ms':int(max(0,firstb-lasta-1)*50)},flush=True)
np.savez(d/'capture.npz',a=a1,b=b1)
print('capture',d,flush=True)
from scipy.signal import correlate
raw=[sf.read(d/f'{i}.wav')[0][:,0] for i in range(2)]
def fit(y,start,end,expected):
 i=int(start*sr);j=int(end*sr);z=y[i:j];q=correlate(x,z,mode='valid',method='fft'); begin=max(0,round((expected+start-.4)*sr)); finish=min(len(q),round((expected+start+1.0)*sr));k=begin+np.argmax(q[begin:finish]);return (k-i)/sr
start0=fit(raw[0],.4,.75,.35);start1=fit(raw[1],.6,.85,11.05)
print('STAGES',json.dumps(dict(reserve=trial, delay=delay, baseline=os.environ.get('TEST_BASELINE')=='1', slow_opens=len(opens), submit_first=first, submit_begins_out=recorded, transition_slot=q, mix_start_out=round(1000*start0,1), mix_start_in=round(1000*start1,1), ahead_of_mix_out_fade_ms=round((start0+11-outs-start1)*1000,1), gap_vs_eof_ms=round((start1-start0-11)*1000,1))),flush=True)
encoder_manager.encoders=[];encoder_manager.stop_auto_connect();integrated_server.stop_all();e.shutdown()
