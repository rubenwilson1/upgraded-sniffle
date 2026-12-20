"""Opt-in Planner integration proof, with real Qt, prepared local WAV and native PCM."""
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
assert case in ('baseline','prepared','priority','cancel','cancel-tail','excluded','expired','unready','m3u')
with tempfile.TemporaryDirectory(prefix='srb-voice-planner-',ignore_cleanup_errors=True) as tmp:
    os.environ.update(LOCALAPPDATA=tmp,APPDATA=tmp,SRB_MAIN_DATA_DIR=tmp,
                      SRB_LAB_HOURLY_PREPARED_INGRESS='0' if case=='baseline' else '1')
    sys.argv[:]=[sys.argv[0],'--profile','VoicePlannerLab']
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager,'_init_speech',lambda _:None):
        import main_app as m
    from scheduled_audio_prep import ScheduledAudioPrep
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
    assert bus._ndriver is not None and hasattr(native_mixer._lib,'srb_queue_gate_strict')
    stamp=[dt.datetime(2026,12,14,13,59,59)]
    m.native_clock.now=lambda:stamp[0];m.native_clock.offset_us=lambda:0
    e.system_settings['publicidad_enabled']=False;e.informativo_events=[]
    e.time_announcement_enabled=True;e.automatic_time_minutes=[0]
    e.time_announcement_format=24;e.time_announcement_folder=tmp;e.manual_time_folder=''
    e.time_fades['enabled']=False;e.fade_settings['enabled']=False;e.toks_settings['enabled']=False
    fs=bus.sample_rate; lock=threading.Lock(); clips=[]; effects=[]
    def create(name,length,channel,level):
        wave=np.zeros((round(length*fs),2),np.float32)
        pos=np.arange(len(wave))/fs
        wave[:,channel]=level+.026*np.sin(2*np.pi*(317 if channel==0 else 1049)*pos)
        path=str(Path(tmp,name+'.wav'));sf.write(path,wave,fs,subtype='FLOAT')
        return path,wave
    loc,voice=create('h14m00',1.317,0,.20)
    first,plain=create('next',.607,1,.28)
    _,high=create('first-in-priority',.607,1,.47)
    hp=str(Path(tmp,'first-in-priority.wav'))
    if case=='m3u':
        playlist=Path(tmp,'planned.m3u');playlist.write_text(Path(first).name+'\n');param=str(playlist)
    else: param=first
    base=dict(kind='Normal',action='Reproducir Archivo de Audio...',param=param,
              name='local-baja',priority='Baja',immediate=False,schedules=[dict(time='14:00:00',days=[6 if case=='excluded' else 0])])
    if case=='expired': base['wait_seconds']=1
    e.scheduled_events=[base]
    if case=='priority':
        e.scheduled_events.append(dict(base,param=hp,name='local-alta',priority='Alta'))
    if case=='unready': w._prepare_upcoming_event_audio=lambda *_:None
    played=w._send_event_metadata
    def mark_metadata(ev):
        effects.append(ev.get('name'));return played(ev)
    w._send_event_metadata=mark_metadata
    class Sink:
        _op_lock=threading.RLock();id='fixture';volume=100;processed=True;is_connected=True;auto_connect=False;send_metadata=False
        def send_audio(self,pcm,*a,**kw):
            with lock:clips.append(pcm.copy())
        def disconnect(self,*a,**kw): pass
    sink=Sink();encoder_manager.encoders=[sink];encoder_manager.send_audio=lambda wet,**kw:sink.send_audio(wet)
    def pump(until,tick=False):
        while time.monotonic()<until:
            app.processEvents()
            if tick:w._on_clock_tick()
            time.sleep(.008)
    try:
        w._on_clock_tick();pump(time.monotonic()+.7,True)
        if case=='priority':
            # Verify the scheduler chooses Alta, with its exact file already ready.
            w._scheduled_audio_prep=ScheduledAudioPrep()
            w._scheduled_audio_prep.offer(hp,streaming=True)
            pump(time.monotonic()+.15)
        with lock:clips.clear()
        start=time.monotonic();stamp[0]=dt.datetime(2026,12,14,14);w._on_clock_tick()
        pump(start+.40,True)
        if case in ('prepared','priority','cancel','cancel-tail','expired'):
            assert getattr(w,'_hourly_local_ingress_trial',None) is not None, list(w._pending_scheduled_events)
        if case=='cancel':
            w._pending_scheduled_events.clear();w._on_clock_tick()
        if case=='cancel-tail':
            while time.monotonic()<start+1.26:
                trial=getattr(w,'_hourly_local_ingress_trial',None)
                if trial is not None and trial.claimed:
                    w._pending_scheduled_events.clear();w._on_clock_tick();break
                pump(time.monotonic()+.009)
            else: raise AssertionError('No reached the native tail claim before cancellation')
        pump(start+1.22);time.sleep(.35);pump(start+3.8,True)
        with lock: pcm=np.concatenate(clips)
        a=np.flatnonzero(np.abs(pcm[:,0])>.09);b=np.flatnonzero(np.abs(pcm[:,1])>.14)
        gap=int(b[0]-a[-1]-1) if len(b) and len(a) else None
        print('PLANNER-GATE',case,'voice_frames',len(a),'next_frames',len(b),'gap_frames',gap,
              'metadata',effects,'pending',len(w._pending_scheduled_events),flush=True)
        assert len(a)==len(voice) and np.max(np.abs(pcm[a,0]-voice[:,0]))<1e-4
        if case in ('excluded','expired','cancel','cancel-tail'):
            assert not len(b) and not effects and not w._pending_scheduled_events
        else:
            expected=np.concatenate((high[:,1],plain[:,1])) if case=='priority' else plain[:,1]
            assert len(b)==len(expected) and np.max(np.abs(pcm[b,1]-expected))<1e-4
            assert gap>=0
            assert effects==(['local-alta','local-baja'] if case=='priority' else ['local-baja']),effects
            assert not w._pending_scheduled_events
            if case in ('prepared','priority'):
                assert gap<=bus.block_size,(case,gap)
            else:
                assert gap>=round(.12*fs),(case,gap)
    finally:
        encoder_manager.encoders=[];e.shutdown()
