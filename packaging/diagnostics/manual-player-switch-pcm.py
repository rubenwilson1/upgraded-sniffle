"""Measure manual Principal/Sintonías handoffs in an isolated profile."""
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
from unittest.mock import patch

import numpy as np
import soundfile as sf
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QListWidgetItem

mode, delay, case = sys.argv[1:]
with tempfile.TemporaryDirectory(prefix='srb-player-switch-', ignore_cleanup_errors=True) as tmp:
    d = Path(tmp)
    os.environ.update(LOCALAPPDATA=tmp, APPDATA=tmp, SRB_MAIN_DATA_DIR=tmp)
    sys.argv[:] = [sys.argv[0], '--profile', 'SwitchLab']
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager, '_init_speech', lambda _: None):
        import main_app as m
    import native_mixer
    import player
    sys.excepthook = sys.__excepthook__
    from stream_encoder import encoder_manager
    for method in ('_startup_services','_start_configured_remote_server','_start_remote_services','_check_updates'):
        setattr(m.RadioAutomationMainWindow, method, lambda *_: None)
    if sys.platform != 'win32':
        m.NativeBusQueue.open = classmethod(lambda cls, frames, cap: cls(native_mixer._lib,frames,cap))
    m.accessibility.speak_player = lambda *_,**__: None
    app=QApplication([]); w=m.RadioAutomationMainWindow(); e=w.audio_engine
    for key in ('_presenter_timer','_tone_timer'):
        getattr(w,key).stop()
    e.scheduler_paused=True
    e.time_announcement_enabled=False
    e.fade_settings.update(enabled=case=='global', curve='linear', **{'in':0,'out':.4,'overlap':.4}, trim_silence=False)
    fs=e.master_bus.sample_rate
    first=d/'out'/'music.wav'; second=d/'in'/'music.wav'
    first.parent.mkdir(); second.parent.mkdir()
    freqs=(317,683)
    for path,f in zip((first, second),freqs):
        x=.25*np.sin(2*np.pi*f*np.arange(fs*4)/fs)
        sf.write(str(path),np.column_stack((x,x)),fs)
    if case=='folder':
        e.folder_fades=[dict(folder=str(first.parent),type='Música',enabled=True,curve='linear',**{'in':0,'out':.4,'overlap':.10})]
    principal=first if mode=='principal-sintonias' else second
    sintonias=second if mode=='principal-sintonias' else first
    w.list_tracks.clear()
    for track in ((first, second) if mode=='principal-principal' else (principal,)):
        w.list_tracks.add_track_path(str(track))
    w.list_tracks.setCurrentRow(0)
    item=QListWidgetItem(sintonias.name);item.setData(Qt.UserRole,str(sintonias));w.deck_sintonias_list.addItem(item);w.deck_sintonias_list.setCurrentRow(0)
    chunks=[]; lock=threading.Lock()
    class Sink:
        _op_lock=threading.RLock();id='capture';is_connected=True;processed=True;volume=100;auto_connect=False;send_metadata=False
        def send_audio(self, block,*_,**__):
            with lock: chunks.append(block[:,0].copy())
        def disconnect(self,*_,**__):pass
    sink=Sink();encoder_manager.encoders=[sink];encoder_manager.send_audio=lambda wet,**kw:sink.send_audio(wet)
    old_open=player.sf.SoundFile; delayed=[]
    def open_media(path,*args,**kwargs):
        if str(path)==str(second) and '_run' in threading.current_thread().name and not delayed:
            delayed.append(time.monotonic());time.sleep(float(delay)/1000)
        return old_open(path,*args,**kwargs)
    player.sf.SoundFile=open_media
    def start(which):
        if which=='principal':w._play_deck(1)
        else:w._play_sintonias(manual=True)
    first_name,second_name=mode.split('-')
    def pump(seconds):
        until=time.monotonic()+seconds
        while time.monotonic()<until:app.processEvents();time.sleep(.004)
    try:
        start(first_name);pump(1.0)
        if mode=='principal-principal':
            w.list_tracks.setCurrentRow(1)
        start(second_name);pump(1.55)
        with lock:pcm=np.concatenate(chunks)
        size=round(fs*.01);t=np.arange(size)/fs; bands=np.array([f(2*np.pi*h*t) for h in freqs for f in (np.sin,np.cos)]).T
        levels=np.linalg.norm((pcm[:len(pcm)//size*size].reshape(-1,size)@np.linalg.pinv(bands).T).reshape(-1,2,2),axis=2)
        a,b=[np.flatnonzero(levels[:,i]>.03) for i in (0,1)]
        assert len(a)>20 and len(b)>20,levels.max(axis=0)
        ramp=10*sum(.03<level<.22 for level in levels[a[0]+20:a[-1]+1,0]); gap=(b[0]-a[-1]-1)*10
        if mode=='principal-principal' and case=='folder' and int(delay)==0:
            assert 260 <= ramp <= 430 and gap < -250, (ramp,gap)
        print(json.dumps(dict(direction=mode,case=case,open_delay_ms=int(delay),overlap_ms=max(0,-int(gap)),gap_ms=max(0,int(gap)),outgoing_ramp_ms=int(ramp),decoder_delay_applied=bool(delayed))),flush=True)
    finally:
        encoder_manager.encoders=[];e.shutdown()
