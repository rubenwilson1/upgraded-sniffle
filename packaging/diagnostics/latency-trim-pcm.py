"""Prove whether the same PCM is trimmed for Enter or the real playback queue."""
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
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

mode, setting = sys.argv[1:3]
assert mode in ('enter', 'cola')
threshold = None if setting == 'off' else int(setting)
with tempfile.TemporaryDirectory(prefix='srb-trim-test-') as tmp:
    os.environ.update(LOCALAPPDATA=tmp, APPDATA=tmp, SRB_MAIN_DATA_DIR=tmp)
    sys.path.insert(0, os.environ.get('SRB_TRIAL_ROOT', str(Path(__file__).resolve().parents[2])))
    sys.argv[:]=[sys.argv[0], '--profile', 'SilenceLab']
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager, '_init_speech', lambda self: None):
        import main_app as m
    sys.excepthook=sys.__excepthook__
    import native_mixer
    import player
    from stream_encoder import encoder_manager
    for name in ('_startup_services','_start_configured_remote_server','_start_remote_services','_check_updates'):
        setattr(m.RadioAutomationMainWindow,name,lambda *_,**__:None)
    if sys.platform != 'win32':
        m.NativeBusQueue.open=classmethod(lambda cls, frames, cap: cls(native_mixer._lib,frames,cap))
    m.accessibility.speak_player=lambda *_,**__:None
    app=QApplication([])
    w=m.RadioAutomationMainWindow()
    e=w.audio_engine
    for timer in ('clock_timer','_presenter_timer','_tone_timer'):
        getattr(w,timer).stop()
    encoder_manager.stop_auto_connect()
    fs=e.master_bus.sample_rate
    root=Path(tmp)
    old,new=root/'lead.wav',root/'padded.wav'
    def tone(duration, amplitude):
        return amplitude*np.sin(2*np.pi*701*np.arange(round(duration*fs))/fs)
    def pad(duration):
        return np.zeros(round(duration*fs))
    source=np.concatenate((pad(.40),tone(.20,.008),tone(.50,.30),pad(.25),tone(.50,.30),tone(.20,.008),pad(.60)))
    for path, signal in ((old,tone(1.2,.30)),(new,source)):
        sf.write(path,np.column_stack((signal,signal)),fs,subtype='FLOAT')
    e.time_announcement_enabled=False
    e.toks_settings['enabled']=False
    e.fade_settings.update(enabled=True,curve='fast',**{'in':0.,'out':0.,'overlap':0.},trim_silence=threshold is not None,silence_db=threshold or -35)
    # Zero fades make the threshold/range measurement independent of crossfade.
    w._playlist_replace([str(old),str(new)],None,w.deck_principal_list,announce=False)
    w.list_tracks.setCurrentRow(0 if mode == 'cola' else 1)
    submissions=[]
    dispatch=[]
    playing={}
    lock=threading.Lock()
    original_play=player.AudioPlayerDeck.play_track
    original_submit=e.master_bus.submit_audio
    def play(deck,path,*args,**kwargs):
        with lock:
            playing[deck.source_id]=str(path)
            if str(path)==str(new):
                dispatch.append((deck,kwargs['trim_silence'],kwargs['silence_db']))
        return original_play(deck,path,*args,**kwargs)
    def submit(source_id,data,*args,**kwargs):
        with lock:
            if playing.get(source_id)==str(new):
                submissions.append(data[:,0].copy())
        return original_submit(source_id,data,*args,**kwargs)
    player.AudioPlayerDeck.play_track=play
    e.master_bus.submit_audio=submit
    try:
        if mode=='enter':
            w.list_tracks.setFocus()
            QTest.keyClick(w.list_tracks, Qt.Key_Return)
        else:
            w._priority_queue=[(1,str(new))]
            w._play_deck(1)
        deadline=time.monotonic()+6
        while time.monotonic()<deadline:
            app.processEvents(); time.sleep(.002)
            # Start and natural end, not just path invocation.
            if submissions and dispatch and not dispatch[0][0].is_playing:
                break
        actual=np.concatenate(submissions)
        d=np.flatnonzero(np.abs(actual)>.10)
        expected={None:(2650,600,800),-35:(1310,30,30),-45:(1710,230,230)}[threshold]
        span=(round(len(actual)*1000/fs),round(d[0]*1000/fs),round((len(actual)-1-d[-1])*1000/fs))
        inner=round((np.diff(d).max()-1)*1000/fs)
        assert len(dispatch)==1 and dispatch[0][1:]==(threshold is not None, threshold or -35),dispatch
        assert all(abs(a-b)<3 for a,b in zip(span,expected)),(mode,threshold,span,expected)
        assert 248 <= inner <= 252,inner
        print(mode,setting,'PCM duration / head / tail (ms):',span,'interior silence ms:',inner,flush=True)
    finally:
        e.shutdown()
