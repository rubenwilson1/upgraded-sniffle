"""Disposable fixture: use the real remote detector and master PCM, no relay/network."""
import datetime as dt
import os
import pathlib
import queue
import sys
import tempfile
import threading
import time

sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[2]))
import numpy as np
import soundfile as sf
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication
import main_app as m
from publicidad import PLAY_ADVERTISING
from publicidad_runtime import AdvertisingRuntime
from stream_encoder import encoder_manager

print("Publicidad: creating QApplication", flush=True)
app=QApplication([])
print("Publicidad: creating radio window", flush=True)
w=m.RadioAutomationMainWindow(); e=w.audio_engine
m.accessibility.speak_player=lambda *a,**kw:None
w._presenter_timer.stop()
w.clock_timer.stop();w._tone_timer.stop()
w._tone_messages=queue.Queue()
wall=dt.datetime(2026,12,14,12)
blocks=[]; lock=threading.Lock(); presented=[]; interrupted=[]
class Sink:
    _op_lock=threading.RLock(); id='fixture'; is_connected=True; processed=True; volume=100; auto_connect=False; send_metadata=False
    def send_audio(self, block,*a,**kw):
        with lock: blocks.append(block[:,0].copy())
    def disconnect(self,*a,**kw): pass
sink=Sink();encoder_manager.encoders=[sink];encoder_manager.send_audio=lambda wet,**kw:sink.send_audio(wet)

class Signals(QObject):
    audio_started=Signal(int)

signals=Signals(); private_bridge=m.DeckSignalBridge(); deck=m.AudioPlayerDeck('Publicidad de prueba',deck_num=99,signal_bridge=private_bridge)
watch=[False]
e.master_bus.remote_tone_callbacks={}
def play(path):
    presented.append(pathlib.Path(path).stem)
    deck.play_track(str(path),-2,100,engine=e,send_to_broadcast=True,config=m.audio_config,
                    on_started=lambda:signals.audio_started.emit(deck._play_token))
    return deck._play_token

def cut(token):
    if deck._play_token == token:
        interrupted.append(token)
        deck.stop();e.master_bus.clear_source(deck.source_id)

rootstage = tempfile.TemporaryDirectory()
prepared = []
def prepare(path, room):
    info = sf.info(path)
    if info.duration <= room:
        return path
    samples,fs=sf.read(path,always_2d=True,dtype='float32',frames=max(1,int(room*info.samplerate)))
    ramp = min(len(samples),int(.25*fs))
    samples[-ramp:] *= np.linspace(1,0,ramp)[:,None]
    target=pathlib.Path(rootstage.name)/('fade-'+str(len(prepared))+'-'+pathlib.Path(path).name)
    sf.write(target,samples,fs)
    prepared.append(target)
    return target
runtime=AdvertisingRuntime(play,cut,time.monotonic,prepare=prepare,hourly_active=lambda:watch[0])
signals.audio_started.connect(runtime.started)
private_bridge.track_finished.connect(lambda id,token:runtime.finished(token,wall) if id==99 else None)
rate=e.master_bus.sample_rate
w._start_line_tone_detector(dict(enabled=True,rules=[dict(kind='DTMF',code='45',action=PLAY_ADVERTISING,line=1)],
   duration=80,gap=2000,gain=100,threshold=-35),'remote:0')
feed=e.master_bus.remote_tone_callbacks[0]
def dial():
    generator=m.DTMFGenerator(16000)
    for digit in '45':
        tone=generator.generate_tone(digit,.32)
        feed(tone,16000);feed(np.zeros(6400,dtype='float32'),16000)
    rule=w._tone_messages.get(timeout=1)
    assert rule['action']==PLAY_ADVERTISING
    return runtime.trigger(rule['action'],wall,hourly_voice=watch[0],exclusions={})

print("Publicidad: synthetic remote detector fixture", flush=True)
with tempfile.TemporaryDirectory() as tmp:
    root=pathlib.Path(tmp); folder=root/'filler';folder.mkdir()
    files=[root/'spot.wav',folder/'a.wav',folder/'b.wav',root/'closing.wav']
    freqs=[317,683,1031,1681]
    for p,f,length in zip(files,freqs,(.24,.31,.31,.24)):
        elapsed=np.arange(round(length*rate))/rate;y=.25*np.sin(2*np.pi*f*elapsed);sf.write(p,np.column_stack((y,y)),rate)
    w.list_tracks.clear();w.list_tracks.add_track_path(str(files[0]));w._pending_scheduled_events.append(dict(name='untouched'))
    assert not dial() and not presented
    trial=os.environ.get('SRB_FADE_CASE','relleno')
    if trial in ('cuña','jingle'):
        y=.25*np.sin(2*np.pi*683*np.arange(round(rate*1.2))/rate);sf.write(files[1],np.column_stack((y,y)),rate)
    sequence=[('cuña',str(files[0]))] if trial=='relleno' else [('cuña',str(files[0])),(trial,str(files[1]))]
    schedule={'wait_seconds':5}; block={'sequence':sequence, 'close_at':'00:01', 'closing':[str(files[3])],
              'fillers':[dict(folders=[str(folder)],windows=[dict(days=[0],start='00:00',end='00:00')])]}
    runtime.offer(schedule,block);watch[0]=True
    assert not dial() and runtime.requested and not presented
    watch[0]=False;assert runtime.trigger(PLAY_ADVERTISING,wall,hourly_voice=False,exclusions={})
    until=time.monotonic()+2.1
    while time.monotonic()<until:
        app.processEvents();runtime.timer(wall);time.sleep(.004)
    assert presented[0]=='spot' and presented[-1]=='closing' and len(presented)>=(5 if trial=='relleno' else 3),presented
    assert prepared and runtime.state is None,(interrupted,runtime.state)
    print("Independent state",len(w._pending_scheduled_events),w.list_tracks.count(),w.relay_live)
    assert len(w._pending_scheduled_events)==1 and w.list_tracks.count()==1 and not w.relay_live
    with lock: pcm=np.concatenate(blocks)
    n=round(rate*.02); t=np.arange(n)/rate
    a=np.array([[abs(np.dot(chunk,np.exp(-2j*np.pi*f*t)))*2/n for f in freqs]
                for chunk in np.array_split(pcm[:len(pcm)//n*n],len(pcm)//n)])
    spot=np.flatnonzero(a[:,0]>.07);closing=np.flatnonzero(a[:,3]>.07)
    assert len(spot) and len(closing) and .90 < .02*(closing[0]-spot[0]) < 1.15,(spot,closing)
    assert not np.any((a[:,3]>.09)&((a[:,1]>.09)|(a[:,2]>.09)))
    closing_idx=closing[0]; envelope=np.max(a[closing_idx-12:closing_idx,1:3],axis=1)
    assert max(envelope[:4]) > max(envelope[-4:])+.035, envelope
    print('Measured preceding fade',trial,np.round(envelope,3).tolist())
    print('PASS Publicidad detector DTMF + PCM',presented,'closing after seconds',round(float(.02*(closing[0]-spot[0])),2),flush=True)
encoder_manager.encoders=[];encoder_manager.stop_auto_connect();e.shutdown()
