"""Disposable integrated Broadcaster proof: one hourly overlay over actual PCM."""
import datetime as dt
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
from unittest.mock import patch

import numpy as np
import soundfile as sf
from PySide6.QtWidgets import QApplication

case=sys.argv[1]
legacy="--legacy" in sys.argv[2:]
assert case in ('overlay','effect','excluded','volume-edit','normal','rebuild','hourly-voice','source-dsp','normal-to-overlay','agc','procesor','source-dsp-to-native')
with tempfile.TemporaryDirectory(prefix='srb-native-toks-app-',ignore_cleanup_errors=True) as tmp:
    os.environ.update(LOCALAPPDATA=tmp,APPDATA=tmp,SRB_MAIN_DATA_DIR=tmp,SRB_LAB_NATIVE_HOURLY_OVERLAY='1')
    sys.argv[:]=[sys.argv[0],'--profile','NativeToksAppLab']
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager,'_init_speech',lambda _:None):
        import main_app as m
    from stream_encoder import encoder_manager
    import native_mixer
    sys.excepthook=sys.__excepthook__
    for name in ('_startup_services','_start_configured_remote_server','_start_remote_services','_check_updates'):
        setattr(m.RadioAutomationMainWindow,name,lambda *a,**kw:None)
    if sys.platform!='win32':
        m.NativeBusQueue.open=classmethod(lambda cls,n,cap:cls(native_mixer._lib,n,cap))
    m.sd.query_devices=lambda *a,**kw:[];m.accessibility.speak_player=lambda *a,**kw:None
    app=QApplication([]);w=m.RadioAutomationMainWindow();e=w.audio_engine;bus=e.master_bus
    for name in ('clock_timer','_presenter_timer','_tone_timer','_ddns_timer','relay_title_timer','_update_timer','_duration_refresh_timer'):
        getattr(w,name).stop()
    encoder_manager.stop_auto_connect()
    owner=bus._native_toks_overlay
    if legacy:
        assert case in {'agc','procesor','effect'}
        owner.sync=lambda *_:None
    target=(owner.utc_us()//1_000_000+3)*1_000_000
    occurrence=dt.datetime(2026,12,20,15,59,55)
    owner._civil=lambda epoch:occurrence+dt.timedelta(seconds=epoch-target/1e6)
    owner._epoch=lambda civil: target/1e6+(civil-occurrence).total_seconds()
    m.native_clock.now=lambda:owner._civil(owner.utc_us()/1e6)
    m.native_clock.offset_us=lambda:0
    bus.vst_enabled=case=='effect'
    effect_input=[]
    def effect(pcm):
        effect_input.append(float(np.max(np.abs(pcm))))
        return pcm*np.float32(.8)
    if case=='effect':bus.vst_chain.process=effect
    source_calls=[]
    if case in {'source-dsp','source-dsp-to-native'}:
        assert not m.audio_config.emision_use_dsp and not hasattr(e.dsp,'process_master')
        # Source DSP has no active production setting in this revision. A
        # diagnostic implementation tests that the worker keeps the old call.
        m.audio_config.emision_use_dsp=True
        e.dsp.enabled=True
        def synthetic_source_dsp(pcm,*,sample_rate):
            source_calls.append((threading.current_thread().name,sample_rate))
            return pcm*np.float32(.65)
        e.dsp.process_master=synthetic_source_dsp
    fs=bus.sample_rate; frames=bus.block_size
    e.system_settings['publicidad_enabled']=False;e.informativo_events=[];e.scheduled_events=[]
    e.time_announcement_enabled=case=='hourly-voice';e.automatic_time_minutes=[0]
    if case=='hourly-voice':
        y=(.18*np.sin(2*np.pi*1597*np.arange(round(.65*fs))/fs)).astype(np.float32)
        sf.write(str(Path(tmp,'h16m00.wav')),y,fs,subtype='FLOAT')
        e.time_announcement_format=24;e.time_announcement_folder=tmp;e.time_fades['enabled']=False
    w.relay_live=True
    rule=dict(dates=[occurrence.date().isoformat()],schedules=[[occurrence.hour,occurrence.minute]],mode='Reproducir en superposición')
    disabled=dict(rule,mode='Desactivar toks horarios')
    e.toks_settings=dict(enabled=True,half=True,hour=True,fade_stop=case=='normal-to-overlay',volume=20,
                         exclusions=[] if case in {'normal','normal-to-overlay'} else [rule])
    original=e.player_toks.legacy.play_track
    gui_calls=[]; gui_when=[]; call_threads=[]
    def trace(*args,**kw):
        gui_calls.append(str(args[0]));gui_when.append(m.native_clock.now().isoformat());call_threads.append(threading.current_thread().name);return original(*args,**kw)
    e.player_toks.legacy.play_track=trace
    lock=threading.Lock(); clips=[]; halt=threading.Event()
    class Sink:
        _op_lock=threading.RLock();id='fixture';volume=100;processed=True;is_connected=True;auto_connect=False;send_metadata=False
        procesor=False;agc=False
        def send_audio(self,pcm,*a,**kw):
            with lock:clips.append((owner.utc_us(),pcm[:,0].copy()))
        def disconnect(self,*a,**kw): pass
    sink=Sink()
    if case=='agc':
        from agc import AGC_START
        bus._agc_live_settings=dict(AGC_START,enabled=True)
        sink.agc=True
    if case=='procesor':
        bus._processor_master_override=True
        sink.procesor=True;sink.processed=False
    encoder_manager.encoders=[sink];encoder_manager.send_audio=lambda wet,**kw:sink.send_audio(wet)
    def feed():
        launch=time.monotonic();pos=0
        while not halt.is_set():
            b=(.26*np.sin(2*np.pi*317*(pos+np.arange(frames))/fs)).astype(np.float32)
            pcm=np.repeat(b[:,None],2,axis=1)
            bus.submit_audio('relay',pcm,fs,dry=pcm)
            pos+=frames;halt.wait(max(0.,launch+pos/fs-time.monotonic()))
    feeder=threading.Thread(target=feed,daemon=True);feeder.start()
    def pump(until,tick=True):
        latest=None
        while owner.utc_us()<until:
            app.processEvents()
            stamp=m.native_clock.now().replace(microsecond=0)
            if tick and stamp!=latest:
                w._on_clock_tick();latest=stamp
            time.sleep(.004)
    try:
        pump(target-890_000)
        assert bus._npumped_driver is not None and bus._npumped_driver.pump_running(), (bus._npump, bus._npump_broken)
        if not legacy and case in {'overlay','effect','excluded','volume-edit','rebuild','hourly-voice','agc','procesor','source-dsp','source-dsp-to-native'}:
            assert owner.state(target)[0]==1,(case,owner.state(target))
        if case=='excluded':
            e.toks_settings=dict(e.toks_settings,exclusions=[rule,disabled])
        if case=='source-dsp-to-native':
            m.audio_config.emision_use_dsp=False
        if case=='volume-edit':
            e.toks_settings=dict(e.toks_settings,volume=40)
        if case=='normal-to-overlay':
            assert bus.toks_fade_deadline
            e.toks_settings=dict(e.toks_settings,exclusions=[rule])
            pump(target-490_000,False)
            assert owner.state(target)[0]==1 and bus.toks_fade_deadline==0.
        if case=='normal' or legacy:
            pump(target+7_200_000)
        else:
            pump(target-440_000)
            time.sleep(1.75)  # UI stalls; the audio and encoder threads remain available.
            snap=owner.state(target)
            if case=='rebuild':
                before=bus._ndriver
                sink.processed=False  # Ordinary daemon rebuild, no production config modified.
                pump(target+1_850_000)
                assert bus._ndriver is not before
            pump(target+7_200_000)
            if case!='excluded':
                assert snap[0] in (2,3) and snap[1]>fs//2,(case,snap)
        with lock: local=list(clips)
        pcm=np.concatenate([a for _,a in local]); n=round(fs*.01);t=np.arange(n)/fs
        basis=np.array([f(2*np.pi*hz*t) for hz in (317,1000,1597) for f in (np.sin,np.cos)]).T
        fit=pcm[:len(pcm)//n*n].reshape(-1,n)@np.linalg.pinv(basis).T
        relay,pips,voice=np.linalg.norm(fit.reshape(-1,3,2),axis=2).T
        runs=np.flatnonzero(np.diff(np.r_[False,pips>.06,False])).reshape(-1,2)
        token_finished=owner.state(target)[0]
        print('PIPS-APP',case,dict(legacy=legacy,runs=runs.tolist(),native_state=token_finished,gui_calls=gui_calls,
                                   gui_when=gui_when,call_threads=call_threads,source_dsp_calls=len(source_calls),effect_calls=len(effect_input),voice_peak=round(float(max(voice)),4)),flush=True)
        if case=='excluded':
            assert len(runs)==0 and not gui_calls and token_finished==0
        else:
            assert len(runs)==6,runs
            index=runs[0,0]*n; block_i,inner=divmod(index,frames)
            delta=(local[block_i][0]-target)/1000+inner/fs*1000
            heard=np.concatenate([np.arange(a,b) for a,b in runs]);pre=runs[0,0]
            levels=[float(np.median(relay[pre-24:pre-5])),float(np.median(relay[heard]))]
            print('PIPS-APP-PCM',case,dict(legacy=legacy,relay_levels=levels,first_encoder_queue_ms=round(delta,3),
                  tone_peak=round(float(np.max(pips[heard])),4)),flush=True)
            if case=='normal':
                assert token_finished==0 and not gui_calls and levels[1]<.03
            elif legacy:
                assert token_finished==0 and len(gui_calls)==1 and delta<150
                if case=='procesor':assert 'encoder:fixture' in bus._procesor_engines
                if case=='agc':assert bus._agc_engines['encoder:fixture']['enabled']
            elif case=='source-dsp':
                assert token_finished==3 and len(gui_calls)==1 and call_threads==['SRB hourly source DSP lab']
                assert source_calls and .118<np.max(pips[heard])<.141
                assert -10<=delta<120,(case,delta)
                assert abs(levels[0]-levels[1])<.012
            else:
                assert not gui_calls and token_finished==3
                if case not in {'agc','procesor'}: assert abs(levels[0]-levels[1])<.012
                if case=='agc':assert 'encoder:fixture' in bus._agc_engines and bus._agc_engines['encoder:fixture']['enabled']
                if case=='procesor':assert 'encoder:fixture' in bus._procesor_engines
                assert -10<=delta<=120,(case,delta)  # 10 ms spectral bins and queue delivery, not device clock
                if case=='effect':
                    assert len(effect_input)>50 and abs(levels[1]-.26*.8)<.012
                if case=='volume-edit':assert np.max(pips[heard])>.36
                if case=='hourly-voice':
                    first_voice=int(np.flatnonzero(voice>.06)[0]); assert first_voice>=runs[-1,1]-1,(first_voice,runs)
    finally:
        halt.set();feeder.join(2);encoder_manager.encoders=[];e.shutdown()
