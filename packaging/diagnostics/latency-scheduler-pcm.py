"""Timed local Planificador event, real Qt and mixed PCM, no broadcast output."""
from argparse import ArgumentParser
import datetime as dt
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
from PySide6.QtWidgets import QApplication

parser=ArgumentParser()
parser.add_argument('--interval',type=int,default=500)
parser.add_argument('--phase',type=int,default=173)
parser.add_argument('--slow-open',type=int,default=0)
parser.add_argument('--cold',action='store_true')
parser.add_argument('--hold-preparation-ms',type=int,default=0)
parser.add_argument('--expect-before-preparation',action='store_true')
parser.add_argument('--handoff',type=float,help='independent immediate-event fade over playing music')
settings=parser.parse_args()
with tempfile.TemporaryDirectory(prefix='srb-latency-local-',ignore_cleanup_errors=True) as tmp:
    root=Path(tmp)
    os.environ.update(LOCALAPPDATA=tmp,APPDATA=tmp,SRB_MAIN_DATA_DIR=tmp)
    sys.argv[:]=[sys.argv[0],'--profile','LatencyLab']
    sys.path.insert(0,os.environ.get('SRB_TRIAL_ROOT',str(Path(__file__).resolve().parents[2])))
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager,'_init_speech',lambda self:None):
        import main_app as m
    sys.excepthook=sys.__excepthook__
    import player
    import scheduled_audio_prep
    import native_mixer
    from stream_encoder import encoder_manager
    for key in ('_startup_services','_start_configured_remote_server','_start_remote_services','_check_updates'):
        setattr(m.RadioAutomationMainWindow,key,lambda *_,**__:None)
    if sys.platform!='win32':
        m.NativeBusQueue.open=classmethod(lambda cls,frames,cap:cls(native_mixer._lib,frames,cap))
    m.accessibility.speak_player=lambda *_,**__:None
    app=QApplication([])
    w=m.RadioAutomationMainWindow()
    e=w.audio_engine
    for timer in ('clock_timer','_presenter_timer','_tone_timer'):
        getattr(w,timer).stop()
    encoder_manager.stop_auto_connect()
    source=root/'event.wav'
    fs=e.master_bus.sample_rate
    t=np.arange(round(fs*(7 if settings.handoff is not None else .44)))/fs
    y=.26*np.sin(2*np.pi*997*t)
    sf.write(source,np.column_stack((y,y)),fs)
    e.time_announcement_enabled=False
    e.toks_settings['enabled']=False
    e.fade_settings['enabled']=False
    if settings.handoff is not None:
        e.fade_settings.update(enabled=True,curve='fast',**{'in':0.,'out':5.,'overlap':5.},trim_silence=True,silence_db=-35)
        e.immediate_music_handoff_seconds=5.  # dormant legacy override must not win
        music_folder=root/'music'; music_folder.mkdir()
        previous=music_folder/'music.wav'
        e.folder_fades=[dict(folder=str(music_folder),type='Música',enabled=True,
            out=settings.handoff,overlap=settings.handoff,**{'in':0.})]
        t0=np.arange(round(fs*10))/fs
        music=.26*np.sin(2*np.pi*311*t0)
        sf.write(previous,np.column_stack((music,music)),fs)
        w._playlist_replace([str(previous)],None,w.deck_principal_list,announce=False)
        w.list_tracks.setCurrentRow(0)
        w._play_deck(1)
    e.system_settings['publicidad_enabled']=False
    base=dt.datetime(2026,12,14,14,0,0)
    start=time.perf_counter()
    clock=lambda:base+dt.timedelta(seconds=(time.perf_counter()-start)+settings.phase/1000)
    m.native_clock.now=clock
    m.native_clock.offset_us=lambda:0
    due=start+2-settings.phase/1000
    e.scheduled_events=[dict(name='Pase sintético',action='Reproducir Archivo de Audio...',param=str(source),kind='Normal',
                             schedules=[dict(time='14:00:02',days=[0])],immediate=True)]
    marks={}
    mark_order=[]
    mixed=[]
    lock=threading.Lock()
    def mark(key):
        with lock:
            if key not in marks:
                marks[key]=time.perf_counter()
                mark_order.append(key)
    if settings.hold_preparation_ms:
        original_lookahead = w._prepare_upcoming_event_audio
        paused = False
        def lookahead(now):
            global paused
            if not paused and now >= base + dt.timedelta(seconds=2):
                paused = True
                mark('lookahead_hold_start')
                time.sleep(settings.hold_preparation_ms/1000)
                mark('lookahead_hold_finish')
            return original_lookahead(now)
        w._prepare_upcoming_event_audio = lookahead
    orig_execute=w._execute_immediate_event
    def execute(ev):
        mark('despacho')
        return orig_execute(ev)
    w._execute_immediate_event=execute
    orig_fade=player.AudioPlayerDeck.begin_handoff_fade
    def begin(deck,token,seconds,on_first_faded_pcm=None):
        assert seconds == settings.handoff
        mark('inicio_fundido_independiente')
        return orig_fade(deck,token,seconds,on_first_faded_pcm)
    player.AudioPlayerDeck.begin_handoff_fade=begin
    orig_play=player.AudioPlayerDeck.play_track
    def play(deck,*args,**kwargs):
        if str(args[0]) != str(source):
            return orig_play(deck,*args,**kwargs)
        if settings.handoff is not None:
            assert kwargs.get('fade_out') == 5.0
            mark('llamada_reproducir_evento')
            if kwargs.get('prepared_audio') is not None:
                mark('usa_audio_preparado')
        for key,label in (('on_opened','archivo_abierto'),('on_started','primer_pcm')):
            old=kwargs.get(key)
            def note(old=old,label=label):
                mark(label)
                if old: old()
            kwargs[key]=note
        return orig_play(deck,*args,**kwargs)
    player.AudioPlayerDeck.play_track=play
    original_open=player.sf.SoundFile
    original_preparation_open=scheduled_audio_prep._open_reader
    io_probe=threading.local()
    def record_open(path):
        if str(path)==str(source) and threading.current_thread() is not threading.main_thread():
            mark('inicio_apertura')
            if settings.slow_open:
                time.sleep(settings.slow_open/1000)
    def opens(path,*args,**kwargs):
        if not getattr(io_probe,'in_preparation_open',False):
            record_open(path)
        return original_open(path,*args,**kwargs)
    def opens_for_preparation(path):
        record_open(path)
        io_probe.in_preparation_open=True
        try:
            return original_preparation_open(path)
        finally:
            io_probe.in_preparation_open=False
    scheduled_audio_prep._open_reader=opens_for_preparation
    player.sf.SoundFile=opens
    class Sink:
        _op_lock=threading.RLock();id='fixture';is_connected=True;processed=True
        volume=100;auto_connect=False;send_metadata=False
        def send_audio(self,block,*_,**__):
            if settings.handoff is None:
                if np.max(np.abs(block))>.08:
                    mark('salida_mezclada')
                return
            mono = block[:,0]
            mixed.append(mono.copy())
            axis = np.arange(len(mono))/fs
            if not len(axis):
                return
            def level(hz):
                return 2*abs(mono @ np.exp(-2j*np.pi*hz*axis))/len(axis)
            if level(997)>.05:
                mark('salida_mezclada')
            if level(311)>.05 and 'salida_mezclada' not in marks:
                marks['ultimo_pcm_musica']=time.perf_counter()
        def disconnect(self,*_,**__):
            pass
    sink=Sink()
    encoder_manager.encoders=[sink]
    encoder_manager.send_audio=lambda wet,**kw:sink.send_audio(wet)
    if settings.cold and hasattr(w,'_prepare_upcoming_event_audio'):
        w._prepare_upcoming_event_audio=lambda *_,**__:None
    initial_cpu=time.process_time()
    w.clock_timer.setTimerType(Qt.PreciseTimer)
    w.clock_timer.start(settings.interval)
    end=start+3.8
    while time.perf_counter()<end:
        app.processEvents()
        time.sleep(.003)
    assert all(key in marks for key in ('despacho','archivo_abierto','primer_pcm','salida_mezclada')), marks
    assert marks['despacho']>=due and marks['primer_pcm']>=due
    if settings.expect_before_preparation:
        assert mark_order.index('despacho') < mark_order.index('lookahead_hold_start'), marks
    pcm_gap_ms = None
    if mixed:
        pcm = np.concatenate(mixed)
        count = round(fs*.005)
        x = np.arange(count)/fs
        basis = np.array([fn(2*np.pi*f*x) for f in (311,997) for fn in (np.sin,np.cos)]).T
        coeffs = pcm[:len(pcm)//count*count].reshape(-1,count)@np.linalg.pinv(basis).T
        power = np.linalg.norm(coeffs.reshape(-1,2,2),axis=2)
        audible = [np.flatnonzero(power[:,i]>.05) for i in range(2)]
        if all(len(a) for a in audible):
            pcm_gap_ms = int(audible[1][0] - audible[0][-1] - 1)*5
    main_stats={key:dict(value) for key,value in e.master_bus._output_stats.items()}
    print(json.dumps(dict(interval_ms=settings.interval, phase_ms=settings.phase, slow_open_ms=settings.slow_open,
          unprepared=settings.cold, handoff_s=settings.handoff, pcm_gap_ms=pcm_gap_ms, elapsed_s=round(time.perf_counter()-start,3), cpu_ms=round((time.process_time()-initial_cpu)*1000,3),
          call_order=mark_order, marks_after_due_ms={k:round((v-due)*1000,3) for k,v in marks.items()}, device_stats=main_stats),ensure_ascii=False),flush=True)
    encoder_manager.encoders=[]
    e.shutdown()
    logging.shutdown()
