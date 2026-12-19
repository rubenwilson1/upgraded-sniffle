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
for key in ('clock_timer','_presenter_timer','_tone_timer'):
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
with tempfile.TemporaryDirectory() as root:
 d=pathlib.Path(root); ret=d/'return'; ret.mkdir(); music=d/'music'; music.mkdir(); freqs=(317,683,1031,1681); lens=(1.6,1.15,.65,1.0)
 paths=[d/'news.wav',d/'second.wav',ret/'return.wav',music/'song.wav']
 for f,x,n in zip(paths,freqs,lens):
  y=.26*np.sin(2*np.pi*x*np.arange(round(fs*n))/fs); sf.write(f,np.column_stack((y,y)),fs)
 e.presenter_settings['rules']=[p.normalize_rule({'name':'synthetic', 'schedules':[{'days':[0],'start':'22:00' if midnight else '08:00','end':'02:00' if midnight else '20:00','profile':{'music_folders':[str(music)],'sections':{'pause_return':{'folders':[str(ret)],'no_background':True}}}}]})]
 w.list_tracks.clear();w.list_tracks.add_track_path(str(paths[-1]));w._playing_row=-1
 event=lambda n,f: dict(name=n,action='Reproducir Archivo de Audio...',param=str(f),kind='Normal',_queue_dispatch=True)
 w._presenter_tick(); w._execute_scheduled_event(event('Informativo',paths[0]))
 if m3u:
  playlist=d/'programme.m3u';playlist.write_text(f"#EXTM3U\n{paths[1]}\n{paths[-1]}\n",encoding='utf-8')
  w._queue_pending_events([dict(event('Música',playlist),m3u_principal=True,block=True)])
 else:
  w._queue_pending_events([event('Segundo',paths[1])])
 now[0] = dt.datetime(2026,12,15,0,0) if midnight else dt.datetime(2026,12,14,12,0);w._presenter_tick()
 assert w._pause_return_due and not e.player_intro.is_playing
 limit=time.monotonic()+7.0
 while time.monotonic()<limit:
  app.processEvents()
  if m3u and getattr(w, '_presenter_m3u_resume', None) is not None:
   w._check_event_lock()
   assert w._event_lock is not None, 'El bloqueo se soltó durante la vuelta'
  time.sleep(.008)
 with lock: audio=np.concatenate(chunks)
 width=round(fs*.02); tm=np.arange(width)/fs; bands=[]
 for y in np.array_split(audio[:len(audio)//width*width], len(audio)//width):
  levels=np.array([abs(np.dot(y,np.exp(-2j*np.pi*x*tm)))*2/len(y) for x in freqs]); bands.append(levels)
 bands=np.array(bands); positions=[]
 for i,n in enumerate(lens):
  k=np.flatnonzero(bands[:,i]>.07);assert len(k)>0, (i,bands.max(axis=0))
  k=np.split(k, np.flatnonzero(np.diff(k)>2)+1)[0]  # first rendition; the playlist may later wrap
  positions.append((k[0],k[-1])); assert (k[-1]-k[0]+1)*.02>n-.10,(i,n,positions)
 assert all(b[0]>a[1] for a,b in zip(positions,positions[1:])),positions
 assert np.max(np.sum(bands[:positions[-1][1]+1]>.09,axis=1))==1
 if m3u: assert w.list_tracks.get_item_path(w.list_tracks.item(1)) == str(paths[-1])
 print('PASS M3U pause return without overlap:' if m3u else 'PASS mixed PCM complete and no overlap:',[(round(a*.02,3),round((b+1)*.02,3)) for a,b in positions],flush=True)
encoder_manager.encoders=[];encoder_manager.stop_auto_connect();e.shutdown();faulthandler.cancel_dump_traceback_later();isolation.cleanup()
