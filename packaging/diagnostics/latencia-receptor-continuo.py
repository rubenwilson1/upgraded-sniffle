"""Time a scheduled take of a receiver already submitting steady PCM, disconnected from airtime."""
import argparse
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
from PySide6.QtWidgets import QApplication

p=argparse.ArgumentParser()
p.add_argument('--previous',type=float,default=0.)
p.add_argument('--event-fade',type=float,default=0.)
p.add_argument('--receiver-fade',type=float,default=0.)
p.add_argument('--control',action='store_true')
p.add_argument('--late-ingress',action='store_true')
p.add_argument('--shared-take',action='store_true')
p.add_argument('--phase',type=int,default=19)
a=p.parse_args()
with tempfile.TemporaryDirectory(prefix='srb-warm-receiver-',ignore_cleanup_errors=True) as tmp:
    root=Path(tmp)
    os.environ.update(LOCALAPPDATA=tmp,APPDATA=tmp,SRB_MAIN_DATA_DIR=tmp)
    sys.argv[:]=[sys.argv[0],'--profile','WarmReceiverLab']
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager,'_init_speech',lambda *_:None):
        import main_app as m
    import native_mixer
    from stream_encoder import encoder_manager
    sys.excepthook=sys.__excepthook__
    for key in ('_startup_services','_start_configured_remote_server','_start_remote_services','_check_updates'):
        setattr(m.RadioAutomationMainWindow,key,lambda *_,**__:None)
    if sys.platform!='win32':
        m.NativeBusQueue.open=classmethod(lambda cls,n,cap:cls(native_mixer._lib,n,cap))
    m.sd.query_devices=lambda *_,**__:[]
    m.accessibility.speak_player=lambda *_,**__:None
    app=QApplication([]); w=m.RadioAutomationMainWindow(); e=w.audio_engine
    for timer in ('clock_timer','_presenter_timer','_tone_timer','_ddns_timer','relay_title_timer','_update_timer','_duration_refresh_timer'):
        getattr(w,timer).stop()
    encoder_manager.stop_auto_connect()
    e.time_announcement_enabled=False; e.toks_settings['enabled']=False
    e.fade_settings.update(enabled=True,overlap=.15,out=.15,**{'in':0.})
    e.system_settings['publicidad_enabled']=False
    bus=e.master_bus; router=bus.remote_audio; receiver=router.receivers[0]
    receiver.fade_in=a.receiver_fade
    receiver.volume=1.0
    receiver.silence_enabled=False
    router.set_receiver_enabled(0,True)
    e.remote_controller.start_receiver=lambda *args,**kw: (_ for _ in ()).throw(AssertionError('Receiver must not reconnect'))
    assert receiver.enabled and not receiver.automatic_active and receiver.muted
    fs=bus.sample_rate; n=bus.block_size
    signal=np.sin(2*np.pi*317*np.arange(n)/fs)
    cosine=np.cos(2*np.pi*317*np.arange(n)/fs)
    programme_axis=2*np.pi*1009*np.arange(n)/fs
    basis=np.linalg.pinv(np.column_stack((signal,cosine,np.sin(programme_axis),np.cos(programme_axis))))
    old=root/'old.wav'; t=np.arange(5*fs)/fs
    y=.22*np.sin(2*np.pi*1009*t)
    sf.write(old,np.repeat(y[:,None],2,axis=1),fs)
    w._playlist_replace([str(old)],None,w.deck_principal_list,announce=False)
    w.list_tracks.setCurrentRow(0)
    marks={}; levels=[]; lock=threading.Lock(); stop=threading.Event()
    ready_probes=[]
    if hasattr(bus, 'warm_remote_pcm'):
        try_ready=bus.warm_remote_pcm
        def observe_ready(index):
            verdict=try_ready(index)
            driver=getattr(bus,'_ndriver',None)
            sid=f'remote:{index+1}'
            last=bus._remote_recent_write.get(sid)
            ready_probes.append(dict(ready=verdict,staging=bus.source_buffer_frames(sid),
                jitter=driver.receiver_queued(index) if driver is not None else 0,
                age_ms=round((time.monotonic()-last)*1000,2) if last is not None else None))
            return verdict
        bus.warm_remote_pcm=observe_ready
    if a.control:
        w._try_warm_remote_handoff=lambda *_,**__:False
    def mark(key, when=None):
        with lock: marks.setdefault(key, time.perf_counter() if when is None else when)
    take=w._execute_immediate_event
    def dispatch(ev):
        if ev.get('action')=='Activar recepción remota': mark('dispatch')
        return take(ev)
    w._execute_immediate_event=dispatch
    activate=router._update_muted
    def gate(index,rx):
        if index==0 and rx.automatic_active and rx.muted:
            mark('gate')  # Snapshot just before the state write, not after its logging.
        return activate(index,rx)
    router._update_muted=gate
    from native_cycle import NativeCycleDriver
    native_config=NativeCycleDriver.receiver_config
    def configure(driver,index,rx,*args,**kwargs):
        if index==0 and rx.automatic_active and not rx.muted:
            mark('native_gate')
        return native_config(driver,index,rx,*args,**kwargs)
    NativeCycleDriver.receiver_config=configure
    class Sink:
        _op_lock=threading.RLock();id='fixture';volume=100;processed=True;is_connected=True
        auto_connect=False;send_metadata=False
        def send_audio(self,pcm,*_,**__):
            mono=np.asarray(pcm)[:,0]; at=time.perf_counter()
            if len(mono)!=n: return
            tracked=basis @ mono
            power=float(np.linalg.norm(tracked[:2]))
            previous=float(np.linalg.norm(tracked[2:]))
            levels.append((at,power,previous))
            for threshold,label in ((.015,'first_likely'),(.06,'first_audible'),(.17,'near_full')):
                if power>=threshold: mark(label,at)
        def disconnect(self,*_,**__): pass
    sink=Sink(); encoder_manager.encoders=[sink]; encoder_manager.send_audio=lambda wet,**kw:sink.send_audio(wet)
    def feed():
        if a.late_ingress and stop.wait(1.72-a.phase/1000): return
        pos=0; zero=time.perf_counter()
        while not stop.is_set():
            samples=(.25*np.sin(2*np.pi*317*(pos+np.arange(n))/fs)).astype(np.float32)
            block=np.repeat(samples[:,None],2,axis=1)
            bus.submit_audio('remote:1',block,fs,dry=block)
            mark('first_ingress')
            pos+=n
            stop.wait(max(0,zero+pos/fs-time.perf_counter()))
    worker=threading.Thread(target=feed,daemon=True); worker.start()
    base=dt.datetime(2026,12,26,14,0,0)
    start=time.perf_counter(); due=start+1.6-a.phase/1000
    m.native_clock.now=lambda:base+dt.timedelta(seconds=time.perf_counter()-start+.4+a.phase/1000)
    m.native_clock.offset_us=lambda:0
    e.scheduled_events=[dict(name='Receptor continuo sintético',action='Activar recepción remota',param='1',kind='Normal',
        schedules=[dict(days=[base.weekday()],time='14:00:02')],immediate=True,
        remote_previous_fade=a.previous,remote_fade_in=a.event_fade)]
    try:
        w._play_deck(1)
        w.clock_timer.start()
        while time.perf_counter()<due+max(1.0,a.previous+a.event_fade+a.receiver_fade+.6):
            app.processEvents(); time.sleep(.002)
        need=('first_ingress','dispatch','gate','native_gate','first_likely','first_audible','near_full')
        assert all(key in marks for key in need), (marks, max(levels,key=lambda x:x[1],default=None))
        if a.late_ingress:
            assert marks['first_ingress'] > due+.08, marks
        else:
            assert marks['first_ingress'] < due-1.0
        assert marks['dispatch']>=due-.005 and marks['dispatch']<=marks['gate']<=marks['native_gate'], marks
        assert marks['first_likely']>=marks['native_gate'], marks
        latencies={key:round((marks[key]-due)*1000,2) for key in need}
        overlap_blocks=sum(1 for _at,remote,old_level in levels if remote>=.06 and old_level>=.02)
        print('RECEIVER-TIMING',json.dumps(dict(previous_ms=round(a.previous*1000),event_fade_ms=round(a.event_fade*1000),
            receiver_fade_ms=round(a.receiver_fade*1000),clock_ms=w.clock_timer.interval(),block_ms=round(n*1000/fs,2),
            native_pumped=bus._npumped_driver is not None,times_from_due_ms=latencies,overlap_blocks=overlap_blocks,
            control=a.control,ready_probes=ready_probes,late_ingress=a.late_ingress,phase=a.phase,
            dispatch_to_gate_ms=round((marks['gate']-marks['dispatch'])*1000,2),
            gate_to_audible_ms=round((marks['first_audible']-marks['gate'])*1000,2),
            native_gate_to_audible_ms=round((marks['first_audible']-marks['native_gate'])*1000,2))),flush=True)
        if a.shared_take:
            assert marks['gate']-marks['dispatch'] <= .028 and 8<=overlap_blocks<=16, (marks,overlap_blocks)
        else:
            assert a.previous < .005 or marks['gate']-marks['dispatch'] >= a.previous-.048, marks
    finally:
        for timer in ('clock_timer','_presenter_timer','_tone_timer'): getattr(w,timer).stop()
        stop.set(); worker.join(2);e.shutdown();logging.shutdown()
