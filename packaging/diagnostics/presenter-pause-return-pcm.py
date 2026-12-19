import datetime as dt, faulthandler, os, pathlib, tempfile, time, threading, sys
from unittest.mock import patch
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
import numpy as np, soundfile as sf
from PySide6.QtWidgets import QApplication
midnight = '--midnight' in sys.argv
m3u = '--m3u' in sys.argv
isolation = tempfile.TemporaryDirectory(prefix='srb-pause-return-', ignore_cleanup_errors=True)
os.environ.update(LOCALAPPDATA=isolation.name, APPDATA=isolation.name, SRB_MAIN_DATA_DIR=isolation.name)
sys.argv[:] = [sys.argv[0], '--profile', 'PauseReturnLab']
faulthandler.dump_traceback_later(25)
import accessibility_manager
with patch.object(accessibility_manager.AccessibilityManager, '_init_speech', lambda _: None):
 import main_app as m
import native_mixer, presentador as p
from stream_encoder import encoder_manager
sys.excepthook=sys.__excepthook__
for key in ('_startup_services','_start_configured_remote_server','_start_remote_services','_check_updates'):
 setattr(m.RadioAutomationMainWindow, key, lambda *_, **__: None)
if sys.platform!='win32':
 m.NativeBusQueue.open=classmethod(lambda cls,frames,cap: cls(native_mixer._lib,frames,cap))
m.sd.query_devices=lambda *_,**__:[]
m.accessibility.speak_player=lambda *a,**k:None
app=QApplication([]); w=m.RadioAutomationMainWindow(); e=w.audio_engine
for key in ('clock_timer','_presenter_timer','_tone_timer','_ddns_timer','relay_title_timer','_update_timer','_duration_refresh_timer'):
 getattr(w,key).stop()
encoder_manager.stop_auto_connect()
now=[dt.datetime(2026,12,14,23,59,58) if midnight else dt.datetime(2026,12,14,11,59,58)]; m.native_clock.now=lambda: now[0]
lock=threading.Lock(); chunks=[]
class Sink:
 _op_lock=threading.RLock(); id='synthetic'; is_connected=True; processed=True; volume=100; auto_connect=False; send_metadata=False
 def send_audio(self, block,*a,**kw):
  with lock: chunks.append(block[:,0].copy())
 def disconnect(self,*a,**kw): pass
sink=Sink();encoder_manager.encoders=[sink];encoder_manager.send_audio=lambda wet,**kw: sink.send_audio(wet)
fs=e.master_bus.sample_rate
# No scheduled fade, physical audio device or ambient app work in this fixture.
e.fade_settings['enabled']=False; e.time_fades['enabled']=False; e.toks_settings['enabled']=False
submitted={}; events=[]
bus_submit=e.master_bus.submit_audio
def trace_submit(source_id, pcm, sample_rate, **kwargs):
 deck=next((d for d in (*e.principal_decks,e.player_intro) if d.source_id==source_id),None)
 if deck is not None:
  key=pathlib.Path(deck.current_track).name
  submitted[key]=submitted.get(key,0)+len(pcm)*fs/sample_rate
 return bus_submit(source_id,pcm,sample_rate,**kwargs)
e.master_bus.submit_audio=trace_submit
for deck in (*e.principal_decks,e.player_intro):
 if deck.signal_bridge is not None:
  deck.signal_bridge.track_finished.connect(lambda number,token: events.append((number,token,time.monotonic())))
with tempfile.TemporaryDirectory() as root:
 d=pathlib.Path(root); ret=d/'return'; ret.mkdir(); music=d/'music'; music.mkdir(); freqs=(317,683,1031,1681); lens=(1.6,1.15,.65,1.0)
 paths=[d/'news.wav',d/'second.wav',ret/'return.wav',music/'song.wav']
 for f,x,n in zip(paths,freqs,lens):
  y=.26*np.sin(2*np.pi*x*np.arange(round(fs*n))/fs); sf.write(f,np.column_stack((y,y)),fs)
 e.presenter_settings['rules']=[p.normalize_rule({'name':'synthetic', 'schedules':[{'days':[0],'start':'22:00' if midnight else '08:00','end':'02:00' if midnight else '20:00','profile':{'music_folders':[str(music)],'sections':{'pause_return':{'folders':[str(ret)],'no_background':True}}}}]})]
 w.list_tracks.clear();w._playing_row=-1
 event=lambda n,f: dict(name=n,action='Reproducir Archivo de Audio...',param=str(f),kind='Normal',_queue_dispatch=True)
 # Warm both the native mixer and the actual file-deck/pump route. A run of
 # silent output proves the callback is alive, not that a new deck is ready.
 warm=d/'warm.wav'; warm_hz=2390
 y=.22*np.sin(2*np.pi*warm_hz*np.arange(round(fs*1.2))/fs)
 sf.write(warm,np.column_stack((y,y)),fs)
 min_ready=time.monotonic()+1.5
 while time.monotonic()<min_ready:
  app.processEvents(); time.sleep(.005)
 w._execute_scheduled_event(event('Warmup',warm))
 end=time.monotonic()+2.5
 while time.monotonic()<end:
  app.processEvents(); time.sleep(.005)
 with lock:
  recorded=np.concatenate(chunks)
  assert np.count_nonzero(np.abs(recorded)>.08)>fs//2, 'el deck/mixer no se estabilizó antes del informativo'
  chunks.clear()
 submitted.clear();events.clear()
 w.list_tracks.add_track_path(str(paths[-1]));w._playing_row=-1
 w._presenter_tick(); w._execute_scheduled_event(event('Informativo',paths[0]))
 if m3u:
  playlist=d/'programme.m3u';playlist.write_text(f"#EXTM3U\n{paths[1]}\n{paths[-1]}\n",encoding='utf-8')
  w._queue_pending_events([dict(event('Música',playlist),m3u_principal=True,block=True)])
 else:
  w._queue_pending_events([event('Segundo',paths[1])])
 now[0] = dt.datetime(2026,12,15,0,0) if midnight else dt.datetime(2026,12,14,12,0);w._presenter_tick()
 assert w._pause_return_due and not e.player_intro.is_playing
 limit=time.monotonic()+13.0
 while time.monotonic()<limit:
  app.processEvents()
  if m3u and getattr(w, '_presenter_music_resume', None) is not None:
   w._check_event_lock()
   assert w._event_lock is not None, 'El bloqueo se soltó durante la vuelta'
  time.sleep(.008)
 with lock: audio=np.concatenate(chunks)
 step=.005; width=round(fs*step); tm=np.arange(width)/fs
 basis=np.array([fun(2*np.pi*x*tm) for x in freqs for fun in (np.sin,np.cos)]).T
 coefficients=audio[:len(audio)//width*width].reshape(-1,width)@np.linalg.pinv(basis).T
 bands=np.linalg.norm(coefficients.reshape(-1,len(freqs),2),axis=2)
 positions=[]
 for i,n in enumerate(lens):
  k=np.flatnonzero(bands[:,i]>.07);assert len(k)>0, (i,bands.max(axis=0))
  segments=np.split(k, np.flatnonzero(np.diff(k)>2)+1)
  k=segments[0]
  positions.append((k[0],k[-1])); assert len(k)*step>n-.10,(i,n,positions,[(len(x), x[0], x[-1]) for x in segments],len(bands),bands.max(axis=0), {name:frames/fs for name,frames in submitted.items()}, events)
 pairs=list(zip(positions,positions[1:]))
 # A sample window at a hard boundary can contain the last samples of A
 # followed immediately by the start of B, with no simultaneous samples.
 # Allow only that single 5 ms window on the ordinary preceding handoffs.
 assert all(b[0]>=a[1] for a,b in pairs[:2]),positions
 assert pairs[-1][1][0]>pairs[-1][0][1],positions  # return must drain before the song
 for i,(a,b) in enumerate(pairs):
  shared=np.flatnonzero((bands[a[0]:b[1]+1,i]>.09)&(bands[a[0]:b[1]+1,i+1]>.09))+a[0]
  assert len(shared)==0 or (i<2 and len(shared)==1 and shared[0]==a[1]==b[0]), (i, shared, positions)
 assert all(submitted.get(path.name,0)/fs >= length-.03 for path,length in zip(paths,lens)), submitted
 if m3u: assert w.list_tracks.get_item_path(w.list_tracks.item(1)) == str(paths[-1])
 print('PASS M3U pause return without overlap:' if m3u else 'PASS mixed PCM complete and no overlap:',[(round(a*step,3),round((b+1)*step,3)) for a,b in positions],flush=True)
encoder_manager.encoders=[];encoder_manager.stop_auto_connect();e.shutdown();faulthandler.cancel_dump_traceback_later();isolation.cleanup()
