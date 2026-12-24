import argparse, logging, os, sys, tempfile, threading, time
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch
import numpy as np
import soundfile as sf
from PySide6.QtWidgets import QApplication

p=argparse.ArgumentParser(description='Protected clock -> scheduled news while automatic reception is active.')
p.add_argument('--delayed',action='store_true')
p.add_argument('--no-clock',action='store_true')
p.add_argument('--following-event',action='store_true')
p.add_argument('--blocked-before-fix',action='store_true')
args=p.parse_args()
with tempfile.TemporaryDirectory(prefix='srb-news-test-',ignore_cleanup_errors=True) as tmp:
    os.environ.update(LOCALAPPDATA=tmp,APPDATA=tmp,SRB_MAIN_DATA_DIR=tmp)
    sys.argv[:]=[sys.argv[0],'--profile','InformativoRutaLab'];sys.path.insert(0,os.environ.get('SRB_TEST_SOURCE',str(Path(__file__).resolve().parents[2])))
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager,'_init_speech',lambda _:None):
        import main_app as m
    import native_mixer
    from stream_encoder import encoder_manager
    sys.excepthook=sys.__excepthook__
    for key in ('_startup_services','_start_configured_remote_server','_start_remote_services','_check_updates'):
        setattr(m.RadioAutomationMainWindow,key,lambda *_,**__:None)
    if sys.platform!='win32':
        m.NativeBusQueue.open=classmethod(lambda cls,n,cap:cls(native_mixer._lib,n,cap))
    m.sd.query_devices=lambda *args,**kw:[]
    m.accessibility.speak_player=lambda *args,**kw:None
    dst=[];lock=threading.Lock();stop=threading.Event()
    app=QApplication([]);w=m.RadioAutomationMainWindow();e=w.audio_engine
    for key in ('clock_timer','_presenter_timer','_tone_timer','_ddns_timer','relay_title_timer','_update_timer','_duration_refresh_timer'):
        getattr(w,key).stop()
    encoder_manager.stop_auto_connect()
    e.time_announcement_enabled=False;e.toks_settings['enabled']=False
    logging.getLogger('programme').addHandler(logging.StreamHandler());logging.getLogger('programme').setLevel(logging.WARNING)
    e.fade_settings['enabled']=False;e.system_settings['publicidad_enabled']=False;e.scheduled_events=[]
    bus=e.master_bus;fs=bus.sample_rate;frames=bus.block_size
    rc=bus.remote_audio.receivers[0]
    def tone(freq,seconds,gain=.24):
        wave=(gain*np.sin(2*np.pi*freq*np.arange(round(seconds*fs))/fs)).astype(np.float32)
        return np.repeat(wave[:,None],2,axis=1)
    news=Path(tmp)/'informativo.wav';sf.write(news,tone(683,1.2),fs)
    e.time_announcement_enabled=not args.no_clock;e.time_announcement_format=24
    e.time_announcement_folder=tmp;e.manual_time_folder='';e.automatic_time_minutes=[0];e.automatic_time_exclusions=[]
    e.time_fades['enabled']=False
    sf.write(Path(tmp)/'h01m00.wav',tone(1000,1),fs)
    now=datetime(2026,12,24,1,0);stamp=[now-timedelta(seconds=6)]
    e.informativo_events=[dict(name='Boletín independiente',action='Reproducir Archivo de Audio...',param=str(news),kind='Normal',schedules=[dict(time='01:00:00',days=[now.weekday()])],immediate=not args.delayed,_informativo_transfer='srb-fixture')]
    if args.following_event:
        after=Path(tmp)/'noches.wav';sf.write(after,tone(1201,.95),fs)
        e.scheduled_events=[dict(name='Programa siguiente',action='Reproducir Archivo de Audio...',param=str(after),
                                 kind='Normal',schedules=[dict(time='01:00:01',days=[now.weekday()])],
                                 immediate=False,priority='Alta')]
    m.native_clock.now=lambda:stamp[0];m.native_clock.offset_us=lambda:0
    class Sink:
        _op_lock=threading.RLock();id='fixture';volume=100;processed=True;is_connected=True;auto_connect=False;send_metadata=False
        def send_audio(self,pcm,*args,**kwargs):
            with lock: dst.append(pcm[:,0].copy())
        def disconnect(self,*args,**kwargs):pass
    sink=Sink();encoder_manager.encoders=[sink];encoder_manager.send_audio=lambda wet,**kw:sink.send_audio(wet)
    def pump(seconds):
        end=time.monotonic()+seconds
        while time.monotonic()<end: app.processEvents();time.sleep(.004)
    rc.enabled=True;bus.remote_audio.set_receiver_automatic(0,True)
    def feed():
        n=0;start=time.monotonic()
        while not stop.is_set():
            wave=(.24*np.sin(2*np.pi*317*(n+np.arange(frames))/fs)).astype(np.float32)
            block=np.repeat(wave[:,None],2,axis=1)
            bus.submit_audio('remote:1',block,fs,dry=block);n+=frames
            stop.wait(max(0,start+n/fs-time.monotonic()))
    worker=threading.Thread(target=feed,daemon=True);worker.start()
    try:
        w._on_clock_tick();pump(.4)
        stamp[0]=now;w._on_clock_tick();pump(.6)
        for i in range(17 if args.following_event else 10):
            stamp[0]=now+timedelta(seconds=.6+.2*i);w._on_clock_tick();pump(.2)
        def measure(blocks):
            pcm=np.concatenate(blocks);n=round(fs*.01);t=np.arange(n)/fs
            basis=np.array([f(2*np.pi*hz*t) for hz in (317,683,1000,1201) for f in (np.sin,np.cos)]).T
            fit=pcm[:len(pcm)//n*n].reshape(-1,n)@np.linalg.pinv(basis).T
            rem,bulletin,pip,after=np.linalg.norm(fit.reshape(-1,4,2),axis=2).T
            active=np.flatnonzero(bulletin>.075);remote=np.flatnonzero(rem>.08)
            speech=np.flatnonzero(pip>.055)
            assert ((len(speech)<=2) if args.no_clock else (len(speech)>=96)) and len(remote)>=17, (len(speech),len(remote))
            later=np.flatnonzero(after>.075)
            if args.following_event and len(active):
                assert len(later)>=85 and active[-1]<=later[0]+1,(active,later)
            result=dict(voice_ms=int(len(speech)*10), bulletin_ms=int(len(active)*10),
                        overlap_ms=int(np.sum(rem[active[3:-3]]>.08)*10),
                        first_bulletin_from_voice_ms=(int(active[0]-speech[-1])*10 if len(active) and len(speech) else None),
                        remote_after_voice_ms=int(np.sum(remote > (speech[-1]+3 if len(speech) else 0))*10))
            return result
        with lock:
            result=measure(dst)
        print('PCM INFORMATIVE/RECEIVER:',result,'automatic=',rc.automatic_active,
              'connection enabled=',rc.enabled,'pending=',len(w._pending_scheduled_events),flush=True)
        assert rc.enabled, 'the receiver link must not be shut down'
        if args.no_clock or args.blocked_before_fix:
            assert result['bulletin_ms']==0 and result['remote_after_voice_ms']>=1000
            assert rc.automatic_active and w._pending_event_dispatch_blocker()=='receptor remoto automático activo'
        else:
            assert 1150<=result['bulletin_ms']<=1240 and result['overlap_ms']==0
            assert -20<=result['first_bulletin_from_voice_ms']<=130 and result['remote_after_voice_ms']==0
            assert not rc.automatic_active and not w._pending_scheduled_events
    finally:
        stop.set();worker.join(2);encoder_manager.encoders=[];e.shutdown();logging.shutdown()
