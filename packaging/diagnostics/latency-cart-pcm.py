"""Real Qt key press and mixed cart PCM, with an isolated profile and no output device."""
from argparse import ArgumentParser
import json
import logging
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

p=ArgumentParser()
p.add_argument('--slow-open',type=int,default=450)
p.add_argument('--cold',action='store_true')
a=p.parse_args()
with tempfile.TemporaryDirectory(prefix='srb-cart-lab-',ignore_cleanup_errors=True) as tmp:
    root=Path(tmp)
    os.environ.update(LOCALAPPDATA=tmp,APPDATA=tmp,SRB_MAIN_DATA_DIR=tmp)
    sys.argv[:]=[sys.argv[0],'--profile','CartLab']
    sys.path.insert(0,os.environ.get('SRB_TRIAL_ROOT',str(Path(__file__).resolve().parents[2])))
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager,'_init_speech',lambda self:None):
        import main_app as m
    sys.excepthook=sys.__excepthook__
    import native_mixer
    import player
    from stream_encoder import encoder_manager
    for key in ('_startup_services','_start_configured_remote_server','_start_remote_services','_check_updates'):
        setattr(m.RadioAutomationMainWindow,key,lambda *_,**__:None)
    if sys.platform!='win32':
        m.NativeBusQueue.open=classmethod(lambda cls,frames,cap:cls(native_mixer._lib,frames,cap))
    app=QApplication([])
    w=m.RadioAutomationMainWindow()
    e=w.audio_engine
    for timer in ('clock_timer','_presenter_timer','_tone_timer'):
        getattr(w,timer).stop()
    encoder_manager.stop_auto_connect()
    clips=[str(root/f'{i}.wav') for i in range(3)]
    rate=e.master_bus.sample_rate
    spectrum=(431,977,1553)
    for idx,path in enumerate(clips):
        t=np.arange(round(rate*.28))/rate
        y=.30*np.sin(2*np.pi*spectrum[idx]*t)
        sf.write(path,np.column_stack((y,y)),rate)
    marks={}
    lock=threading.Lock()
    files_opened=[]
    def mark(key):
        with lock:
            marks.setdefault(key,time.monotonic())
    orig=player.sf.SoundFile
    def opens(path,*args,**kwargs):
        if str(path)==clips[1] and threading.current_thread() is not threading.main_thread():
            with lock:
                files_opened.append(('B',threading.current_thread().name,time.monotonic()))
            if a.slow_open:
                time.sleep(a.slow_open/1000)
        return orig(path,*args,**kwargs)
    player.sf.SoundFile=opens
    orig_play=player.AudioPlayerDeck.play_track
    def play(deck,*args,**kwargs):
        if deck.deck_num==92:
            mark('orden_deck')
            old=kwargs.get('on_started')
            def audio_first():
                mark('primer_pcm')
                if old: old()
            kwargs['on_started']=audio_first
            kwargs['on_opened']=lambda:mark('archivo_abierto')
        return orig_play(deck,*args,**kwargs)
    player.AudioPlayerDeck.play_track=play
    def speak(text,*_,**__):
        if text=='Clip B':
            mark('confirmacion_voz')
    m.accessibility.speak_player=speak
    seen=set()
    class Sink:
        _op_lock=threading.RLock();id='fixture';is_connected=True;processed=True
        volume=100;auto_connect=False;send_metadata=False
        def send_audio(self,block,*_,**__):
            wave=block[:,0]
            if np.max(np.abs(wave))>.08:
                t=np.arange(len(wave))/rate
                strength=[abs(np.dot(wave,np.exp(-2j*np.pi*freq*t)))*2/len(wave) for freq in spectrum]
                if max(strength)>.07:
                    seen.add(int(np.argmax(strength)))
                    mark('salida_mezclada')
        def disconnect(self,*_,**__):
            pass
    sink=Sink()
    encoder_manager.encoders=[sink]
    encoder_manager.send_audio=lambda wet,**kw:sink.send_audio(wet)
    for i,path in enumerate(clips):
        w._pisador_pages[0]['slots'][i]=dict(path=path,name=f'Clip {chr(65+i)}',music=34,volume=75)
    warmed=hasattr(w,'_prepare_pisador_page') and not a.cold
    if warmed:
        w._prepare_pisador_page()
        until=time.monotonic()+1.8
        while w._pisador_cache._loading and time.monotonic()<until:
            app.processEvents();time.sleep(.003)
        assert w._pisador_cache.get(clips[1]) is not None
    assert not marks and not seen
    w.show();w.activateWindow();QApplication.setActiveWindow(w);w.list_tracks.setFocus();app.processEvents()
    start=time.monotonic()
    mark('tecla')
    QTest.keyClick(w,Qt.Key.Key_2)
    end=start+2.4
    while time.monotonic()<end:
        app.processEvents();time.sleep(.003)
    try:
        assert all(key in marks for key in ('orden_deck','archivo_abierto','primer_pcm','salida_mezclada','confirmacion_voz')),marks
        assert seen=={1},seen
        assert abs(e.master_bus.pisador_gain-.34)<1e-6
        assert w._pisador_deck.volume_pct==75
        if warmed:
            assert len(files_opened)==1 and files_opened[0][2]<start, files_opened
        print(json.dumps(dict(warmed=warmed,slow_open_ms=a.slow_open,selected='2',
             marks_after_key_ms={k:round((v-start)*1000,3) for k,v in marks.items()},
             read_starts_ms=[(label,worker,round((seen-start)*1000,3)) for label,worker,seen in files_opened]),ensure_ascii=False),flush=True)
    finally:
        w._stop_pisador()
        encoder_manager.encoders=[]
        e.shutdown()
        logging.shutdown()
