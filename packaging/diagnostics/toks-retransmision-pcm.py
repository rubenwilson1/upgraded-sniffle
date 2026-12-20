"""Schedule and mix true hourly pips over an isolated, continuous relay."""
import argparse
import datetime as dt
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
from unittest.mock import patch

import numpy as np
from PySide6.QtWidgets import QApplication

p=argparse.ArgumentParser()
p.add_argument('case',choices=('en-punto','omitido','minuto','medianoche','excluido','conflicto','normal','normal-omitido','vence-en-tick','planificador','retroceso'))
p.add_argument('--observe',action='store_true')
p.add_argument('--remote',action='store_true',help='feed the native remote receiver instead of the URL relay')
p.add_argument('--half',action='store_true',help='schedule the signal at :29:55')
p.add_argument('--midnight',action='store_true',help='use the hour boundary at midnight')
a=p.parse_args()
with tempfile.TemporaryDirectory(prefix='srb-toks-relay-',ignore_cleanup_errors=True) as tmp:
    os.environ.update(LOCALAPPDATA=tmp,APPDATA=tmp,SRB_MAIN_DATA_DIR=tmp)
    sys.argv[:]=[sys.argv[0],'--profile','ToksRelayLab']
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager,'_init_speech',lambda _:None):
        import main_app as m
    import native_mixer
    from stream_encoder import encoder_manager
    sys.excepthook=sys.__excepthook__
    for name in ('_startup_services','_start_configured_remote_server','_start_remote_services','_check_updates'):
        setattr(m.RadioAutomationMainWindow,name,lambda *args:None)
    if sys.platform!='win32':
        m.NativeBusQueue.open=classmethod(lambda cls,n,cap:cls(native_mixer._lib,n,cap))
    m.sd.query_devices=lambda *args,**kw:[]
    m.accessibility.speak_player=lambda *args,**kw:None
    app=QApplication([]); w=m.RadioAutomationMainWindow(); e=w.audio_engine
    for name in ('clock_timer','_presenter_timer','_tone_timer','_ddns_timer','relay_title_timer','_update_timer','_duration_refresh_timer'):
        getattr(w,name).stop()
    encoder_manager.stop_auto_connect()
    e.time_announcement_enabled=False;e.system_settings['publicidad_enabled']=False
    e.informativo_events=[];e.scheduled_events=[]
    w.relay_live=not a.remote
    second=dt.datetime(2026,12,19,23,59,55) if a.case=='medianoche' or a.midnight else dt.datetime(2026,12,20,15,59,55)
    if a.half:
        second=second.replace(minute=29)
    clock=[second-dt.timedelta(seconds=2)]
    m.native_clock.now=lambda:clock[0]
    m.native_clock.offset_us=lambda:0
    rule=dict(dates=[second.date().isoformat()],schedules=[[second.hour,second.minute]],mode='Reproducir en superposición')
    cancel=dict(rule,mode='Desactivar toks horarios')
    e.toks_settings.update(enabled=True,half=a.half,hour=not a.half,fade_stop=True,previous_fade_duration=4.,volume=20,
                           exclusions=[] if a.case in {'normal','normal-omitido'} else [cancel] if a.case=='excluido' else [rule,cancel] if a.case=='conflicto' else [rule])
    planner_dispatched=[]
    if a.case=='planificador':
        w._execute_scheduled_event=lambda event: planner_dispatched.append(event.get('name'))
        e.scheduled_events=[dict(name='evento de prueba',action='Reproducir Archivo de Audio...',
                                 param='no-hace-falta-archivo.wav', kind='Normal',immediate=False,
                                 schedules=[dict(time=second.strftime('%H:%M:%S'),days=[second.weekday()])])]
    bus=e.master_bus; fs=bus.sample_rate; frames=bus.block_size
    if a.remote:
        bus.remote_audio.receivers[0].enabled=True
        bus.remote_audio.set_receiver_automatic(0,True)
    source='remote:1' if a.remote else 'relay'
    clips=[];source_lock=threading.Lock();stop=threading.Event()
    class Sink:
        _op_lock=threading.RLock();id='fixture';volume=100;processed=True;is_connected=True;auto_connect=False;send_metadata=False
        def send_audio(self,pcm,*args,**kwargs):
            with source_lock: clips.append(pcm[:,0].copy())
        def disconnect(self,*args,**kwargs): pass
    sink=Sink();encoder_manager.encoders=[sink];encoder_manager.send_audio=lambda wet,**kw:sink.send_audio(wet)
    def feed():
        period=frames/fs; launch=time.monotonic();pos=0
        while not stop.is_set():
            phase=2*np.pi*317*(pos+np.arange(frames))/fs
            block=np.repeat((.26*np.sin(phase)).astype(np.float32)[:,None],2,axis=1)
            bus.submit_audio(source,block,fs,dry=block)
            pos+=frames
            stop.wait(max(0,launch+pos/fs-time.monotonic()))
    worker=threading.Thread(target=feed,daemon=True); worker.start()
    def pump(seconds):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            app.processEvents();time.sleep(.004)
    try:
        pump(.7)
        with source_lock: clips.clear()
        w._on_clock_tick(); deadline_before=bus.toks_fade_deadline
        # The normal-mode expiry control leaves the GUI clock untouched while
        # actual PCM traverses the end of the missed signal's time window.
        resume_samples=None
        if a.case=='normal-omitido':
            pump(3.70)
            with source_lock: resume_samples=sum(map(len,clips))
        else:
            pump(.32)
        skip=5 if a.case in {'minuto','medianoche'} else 1 if a.case in {'omitido','planificador','retroceso'} else 2 if a.case=='normal-omitido' else 0
        clock[0]=second+dt.timedelta(seconds=skip,microseconds=400000 if a.case=='en-punto' else 0)
        if a.case=='vence-en-tick':
            old_match=m.native_scheduler.rules_match_at
            def slow_match(*args,**kw):
                result=old_match(*args,**kw)
                clock[0]=second+dt.timedelta(seconds=1)
                return result
            with patch.object(m.native_scheduler,'rules_match_at',slow_match):
                w._on_clock_tick()
        else:
            w._on_clock_tick()
        active=getattr(w,'_hourly_tok_playback',None)
        deck_num=active[0].deck_num if active else None
        w._on_clock_tick()  # a repeated GUI poll cannot emit another signal
        assert getattr(w,'_hourly_tok_playback',None)==active
        if a.case=='retroceso':
            clock[0]=second
            m.native_clock.offset_us=lambda:-1000000
            w._on_clock_tick()
            assert getattr(w,'_hourly_tok_playback',None) is None
        if a.case=='planificador':
            assert planner_dispatched==['evento de prueba'], planner_dispatched
        assert (bus.remote_audio.receivers[0].automatic_active if a.remote
                else w.relay_live and not w.relay.local_break.is_set())
        pump(6.9 if a.case in {'en-punto','normal'} or a.observe else .50)
        with source_lock: pcm=np.concatenate(clips)
        n=round(fs*.01); t=np.arange(n)/fs
        basis=np.array([f(2*np.pi*hz*t) for hz in (317,1000) for f in (np.sin,np.cos)]).T
        fit=pcm[:len(pcm)//n*n].reshape(-1,n)@np.linalg.pinv(basis).T
        amplitude=np.linalg.norm(fit.reshape(-1,2,2),axis=2)
        relay,toks=amplitude.T
        heard=np.flatnonzero(toks>.053)
        before=float(np.median(relay[6:20])); after=float(np.median(relay[-30:-5]))
        during=float(np.median(relay[heard])) if len(heard) else None
        token_runs=np.flatnonzero(np.diff(np.r_[False,toks>.053,False])).reshape(-1,2)
        dips=int(np.count_nonzero(relay<.85*.26))*10
        print('TOKS/PCM',source,a.case,dict(deck=deck_num,fade_armed=bool(deadline_before),relay_before=round(before,4),
              relay_during=round(during,4) if during is not None else None,relay_after=round(after,4),
              pulses=len(token_runs),low_ms=dips),flush=True)
        if a.observe:
            pass
        elif a.case=='normal-omitido':
            assert deck_num is None and len(heard)==0 and deadline_before and bus.toks_fade_deadline==0.
            assert abs(after-.26)<.008 and max(relay[max(0,resume_samples//n-35):resume_samples//n])>.245, (after,resume_samples)
        elif a.case in {'omitido','minuto','medianoche','excluido','conflicto','vence-en-tick','planificador','retroceso'}:
            assert deck_num is None and not len(heard) and abs(before-.26)<.008 and abs(after-.26)<.008
            assert not deadline_before
        elif a.case=='normal':
            assert deck_num in (1,5) and deadline_before and len(token_runs)==6
            assert during is not None and during<.03 and abs(after-.26)<.008
        else:
            assert deck_num==90 and not deadline_before and len(token_runs)==6,token_runs
            assert all(abs(gain-.26)<.008 for gain in (before,during,after)),(before,during,after)
            assert np.percentile(relay[heard],5)>.245,relay[heard]
            assert np.percentile(relay[heard[0]:heard[-1]+1],5)>.245, dips
    finally:
        stop.set();worker.join(2);encoder_manager.encoders=[];e.shutdown()
