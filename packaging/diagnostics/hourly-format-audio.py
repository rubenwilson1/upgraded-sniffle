import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import datetime as dt, numpy as np, tempfile, pathlib, time, types, threading
import soundfile as sf
from PySide6.QtWidgets import QApplication
import main_app as m
from stream_encoder import encoder_manager
app=QApplication([]);w=m.RadioAutomationMainWindow();e=w.audio_engine
m.accessibility.speak_player=lambda *a,**k:None
original=e.player_principal.play_track
original_find=w._find_time_announcement
reported=[]; metrics={}; cap_lock=threading.Lock()
class Sink:
 _op_lock=threading.RLock(); id='synthetic'; is_connected=True; processed=True; volume=100; auto_connect=False; send_metadata=False
 def send_audio(self, block,*a,**kw):
  with cap_lock: metrics.setdefault('chunks',[]).append(block[:,0].copy())
 def disconnect(self,*a,**kw):pass
sink=Sink();encoder_manager.encoders=[sink];encoder_manager.send_audio=lambda wet,**kw: sink.send_audio(wet)
def play(*a,**kw):
 reported.append(a[0]);return original(*a,**kw)
e.player_principal.play_track=play
fs=e.master_bus.sample_rate
with tempfile.TemporaryDirectory() as td:
 d=pathlib.Path(td)
 for fmt in (12,24):
  home=d/str(fmt);home.mkdir();e.time_announcement_format=fmt;e.manual_time_folder='';e.time_announcement_folder=str(home)
  for key in ([0,1,11] if fmt==12 else [0,1,11,12,13,23]):
   sig=.3*np.sin(2*np.pi*(660+key*43)*np.arange(fs//3)/fs); sf.write(home/f'h{key:02d}m00.wav',np.column_stack((sig,sig)),fs)
  for hour in (0,1,11,12,13,23):
   stamp=dt.datetime(2026,12,14,hour);e.stop_principal();time.sleep(.07)
   with cap_lock: metrics['chunks']=[]
   reported.clear(); assert w._start_automatic_hourly_announcement(stamp),(fmt,hour)
   limit=time.monotonic()+.65; nz=0
   while time.monotonic()<limit:
    app.processEvents();time.sleep(.02)
    with cap_lock:
     if metrics['chunks']: nz=max(np.max(np.abs(c)) for c in metrics['chunks'])
    if nz>.02:break
   assert nz>.02,(fmt,hour,nz)
   print(fmt,f'{hour:02d}:00',pathlib.Path(reported[0]).name,'peak',round(float(nz),3),flush=True)
 # Conflict can select an existing placeholder directory over an actual clip in a secondary folder.
 main=d/'manual'; main.mkdir(); (main/'H00M00.MP3').mkdir(); e.time_announcement_format=12
 hit=original_find(dt.datetime(2026,12,14),str(main),str(d/'12'))
 print('DIRECTORY FALLBACK',hit,pathlib.Path(hit).is_file())
encoder_manager.encoders=[];encoder_manager.stop_auto_connect();e.shutdown()
with tempfile.TemporaryDirectory() as a:
 root=pathlib.Path(a)
 for n in ('h00m00.wav','h12m00.wav','h02m00.wav','h14m00.wav'):(root/n).write_bytes(b'synthetic presence only')
 for hour in (0,2,12,14):
  stamp=dt.datetime(2026,12,14,hour)
  names=[]
  for fmt in (12,24):
   e.time_announcement_format=fmt
   names.append(pathlib.Path(original_find(stamp,str(root))).name)
  print('MODE PREFIX',hour,*names,flush=True)
  assert names=={0:['h00m00.wav']*2,2:['h02m00.wav']*2,12:['h00m00.wav','h12m00.wav'],14:['h02m00.wav','h14m00.wav']}[hour]
