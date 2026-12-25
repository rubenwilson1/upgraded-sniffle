"""Local HTTP relay and synthetic receiver, sampled at the real encoder bus."""
import logging,os,sys,time,tempfile,threading
from unittest.mock import patch
import numpy as np
from PySide6.QtWidgets import QApplication
root=sys.argv[1]; mode=sys.argv[2]; sys.path.insert(0,root)
with tempfile.TemporaryDirectory(prefix='srb-air-isolation-') as tmp:
    os.environ.update(LOCALAPPDATA=tmp,APPDATA=tmp,SRB_MAIN_DATA_DIR=tmp)
    sys.argv[:]=[sys.argv[0],'--profile','AirIsolationLab']
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager,'_init_speech',lambda _:None):
        import main_app as m
    import native_mixer
    if mode=='python': m.NativeCycleDriver=m.NativeEngine=m.NativeRemoteMix=None
    if mode=='split': m.NativeCycleDriver=None
    from stream_encoder import encoder_manager
    sys.excepthook=sys.__excepthook__
    for key in ('_startup_services','_start_configured_remote_server','_start_remote_services','_check_updates'):
        setattr(m.RadioAutomationMainWindow,key,lambda *_,**__:None)
    if sys.platform!='win32':
        m.NativeBusQueue.open=classmethod(lambda cls,n,cap:cls(native_mixer._lib,n,cap))
    m.sd.query_devices=lambda *_,**__:[]
    m.accessibility.speak_player=lambda *a,**kw:None
    app=QApplication([]); w=m.RadioAutomationMainWindow(); e=w.audio_engine
    for name in ('clock_timer','_presenter_timer','_tone_timer','_ddns_timer','relay_title_timer','_update_timer','_duration_refresh_timer'):
        getattr(w,name).stop()
    encoder_manager.stop_auto_connect(); e.time_announcement_enabled=False;e.toks_settings['enabled']=False
    bus=e.master_bus; bus.vst_enabled=False;fs=bus.sample_rate; frames=bus.block_size
    bus.remote_tone_callbacks={}
    # Capture pre-encoder PCM without opening any sound device.
    type(bus)._output=lambda *args:None
    bus.remote_monitor_slots.add(0)
    rec=bus.remote_audio.receivers[0]
    import soundfile as sf
    from pathlib import Path
    rec.monitor_destinations = {'monitor'}
    rec.volume=1.0;rec.buffer_ms=50
    bus.remote_audio.set_receiver_enabled(0,True)
    music=Path(tmp)/'local.wav'; nextfile=Path(tmp)/'next.wav'
    for fn,hz in ((music,683),(nextfile,823)):
        signal=(.24*np.sin(2*np.pi*hz*np.arange(round(16*fs))/fs)).astype(np.float32)
        sf.write(fn,np.repeat(signal[:,None],2,axis=1),fs)
    e.fade_settings.update(enabled=False, trim_silence=False)
    w._playlist_replace([str(music),str(nextfile)],None,w.deck_principal_list,announce=False)
    w.deck_principal_list.setCurrentRow(0)
    from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
    payload=music.read_bytes()
    gate=threading.Event()
    requested=threading.Event()
    failed_request=threading.Event()
    class HttpAudio(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path=='/unavailable.wav':
                failed_request.set()
                self.send_error(503)
                return
            if self.path=='/wait.wav':
                requested.set()
                gate.wait(8)
            self.send_response(200);self.send_header('Content-Type','audio/wav')
            self.send_header('Content-Length',str(len(payload)));self.end_headers()
            try:self.wfile.write(payload)
            except OSError:pass
        def log_message(self,*args):pass
    http=ThreadingHTTPServer(('127.0.0.1',0),HttpAudio)
    httpt=threading.Thread(target=http.serve_forever,daemon=True);httpt.start()
    event=dict(id='lab',name='Receptor de laboratorio', action='Activar recepción remota',param='1',kind='Normal',immediate=False,
               connection_enabled=True,connection_type='MF',connection_source='remote',connection_source_number=1,
               mf_c_hz=11.,mf_c_seconds=2,connection_wait=1,disabled=False)
    e.scheduled_events=[event]
    planner=m.RadioScheduler(e,w);planner.list_events.setCurrentRow(0)
    heard=[];lock=threading.Lock()
    class Sink:
        _op_lock=threading.RLock();id='fixture';volume=100;processed=False;is_connected=True;auto_connect=False;send_metadata=False
        def send_audio(self,pcm,*a,**k):
            with lock: heard.append((time.monotonic(),pcm[:,0].copy()))
        def disconnect(self,*a,**k):pass
    sink=Sink();encoder_manager.encoders=[sink];encoder_manager.send_audio=lambda wet,**kw:sink.send_audio(wet)
    stop=threading.Event(); omit=threading.Event()
    def feed():
        pos=0;zero=time.monotonic()
        while not stop.is_set():
            x=(.25*np.sin(2*np.pi*317*(pos+np.arange(frames))/fs)).astype(np.float32)
            block=np.repeat(x[:,None],2,axis=1)
            if not omit.is_set(): bus.submit_audio('remote:1',block,fs,dry=block)
            pos+=frames;stop.wait(max(0,zero+pos/fs-time.monotonic()))
    def pump(seconds):
        until=time.monotonic()+seconds
        while time.monotonic()<until: app.processEvents();time.sleep(.004)
    def slope(pcm,hz):
        # Fit sine/cosine after removing all fixture carriers, which need not land on a bin.
        n=np.arange(len(pcm)); matrix=np.transpose([fn(2*np.pi*f*n/fs) for f in (317,683,823) for fn in (np.sin,np.cos)])
        v=np.linalg.lstsq(matrix,pcm,rcond=None)[0];i={317:0,683:2,823:4}[hz]
        return float(np.linalg.norm(v[i:i+2]))
    worker=threading.Thread(target=feed,daemon=True);worker.start()
    try:
        url='http://127.0.0.1:'+str(http.server_port)+'/fixture.wav'
        first=dict(name='Retransmisión del banco',action='Iniciar retransmisión',param=url,kind='Normal',immediate=True,_manual_dispatch=True)
        w._execute_immediate_event(first)
        for _ in range(32):
            pump(.1)
            if w.relay_live and w.relay.ready.is_set(): break
        pump(.65);assert w.relay_live and w.relay.ready.is_set() and not rec.automatic_active
        process=w.relay.process
        assert bus.effective_remote_monitor_slots()=={0}
        planner._run_event();pump(.3)
        assert w.relay_live and not rec.automatic_active and w.relay.process is process
        assert (0,'connection',0) in w._remote_event_tones
        f=bus.remote_tone_callbacks[0];tone_fs=16000
        wave=(.25*np.sin(2*np.pi*11*np.arange(3*tone_fs)/tone_fs)).astype(np.float32)
        for start in range(0,len(wave),320):f(np.repeat(wave[start:start+320,None],2,axis=1),tone_fs)
        before=time.monotonic();w._poll_tone_actions();pump(.85)
        assert rec.automatic_active and not rec.muted and not w.relay_live and w.relay.stop_event.is_set()
        drain=time.monotonic()+2
        while w.relay.thread.is_alive() and time.monotonic()<drain:
            pump(.05)
        assert not w.relay.thread.is_alive() and process.poll() is not None
        def amplitudes(since, aggregate=np.median):
            with lock: audio=[f for t,f in heard if t>since+.23]
            assert len(audio)>9,len(audio)
            return tuple(float(aggregate([slope(f,hz) for f in audio])) for hz in (317,683,823))
        a=amplitudes(before); assert a[0]>.2 and a[1]<.005,a
        omit.set();since=time.monotonic();pump(.9)
        a=amplitudes(since,max);assert a[0]<.005 and a[1]<.005,a
        assert rec.automatic_active and bus.effective_remote_monitor_slots()=={0}
        omit.clear()
        w._execute_immediate_event(dict(first,param='invalid://relay'))
        pump(.25);assert rec.automatic_active and not w.relay_live
        pending_url='http://127.0.0.1:'+str(http.server_port)+'/unavailable.wav'
        w._execute_immediate_event(dict(first,param=pending_url))
        for _ in range(30):
            pump(.08)
            if failed_request.is_set():break
        pump(.3)
        assert failed_request.is_set() and rec.automatic_active and not w.relay_live
        url2='http://127.0.0.1:'+str(http.server_port)+'/wait.wav'
        before=time.monotonic();w._execute_immediate_event(dict(first,param=url2));pump(.56)
        for _ in range(25):
            if requested.is_set():break
            pump(.12)
        assert requested.is_set(), 'FFmpeg did not request the delayed URL'
        a=amplitudes(before);assert rec.automatic_active and a[0]>.20 and a[1]<.005,a
        gate.set()
        for _ in range(36):
            pump(.1)
            if w.relay_live and w.relay.ready.is_set():break
        assert not rec.automatic_active and rec.enabled and w.relay_live and w.relay.ready.is_set()
        after=time.monotonic();pump(.65)
        a=amplitudes(after);assert a[0]<.005 and a[1]>.20,a
        assert bus.effective_remote_monitor_slots()=={0}
        print(mode,'PASS: URL waits for receiver tone, old URL closes, receiver holes are silent, invalid/waiting URL keeps receiver, ready URL replaces it, independent monitor preserved',flush=True)
    finally:
        gate.set()
        stop.set();worker.join(1);w.relay.stop_stream();e.stop_principal();bus.stop();w.hide();http.shutdown();http.server_close();httpt.join(1)
        # Windows cannot delete the temporary profile while the product's
        # RotatingFileHandler still holds error.log. Detach it first, so the
        # context can delete the folder and the exit code stays clean.
        logger=logging.getLogger()
        for handler in tuple(logger.handlers):
            filename=getattr(handler,'baseFilename',None)
            if filename and Path(filename).resolve().is_relative_to(Path(tmp).resolve()):
                logger.removeHandler(handler);handler.close()
        logging.shutdown()
