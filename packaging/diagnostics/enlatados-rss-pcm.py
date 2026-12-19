"""Isolated native playback of a synthetic RSS episode after offline precache."""
import datetime as dt
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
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


with tempfile.TemporaryDirectory(prefix='srb-enlatados-pcm-',ignore_cleanup_errors=True) as tmp:
    root=Path(tmp)
    os.environ.update(LOCALAPPDATA=tmp,APPDATA=tmp,SRB_MAIN_DATA_DIR=tmp)
    sys.argv[:]=[sys.argv[0],'--profile','EnlatadosRSSLab']
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager,'_init_speech',lambda _:None):
        import main_app as m
    import native_mixer
    from stream_encoder import encoder_manager
    sys.excepthook=sys.__excepthook__
    for key in ('_startup_services','_start_configured_remote_server','_start_remote_services','_check_updates'):
        setattr(m.RadioAutomationMainWindow,key,lambda *_:None)
    if sys.platform!='win32':
        m.NativeBusQueue.open=classmethod(lambda cls,frames,cap:cls(native_mixer._lib,frames,cap))
    m.sd.query_devices=lambda *_ ,**__:[]
    m.accessibility.speak_player=lambda *_ ,**__:None
    app=QApplication([]);w=m.RadioAutomationMainWindow();e=w.audio_engine
    for timer in ('clock_timer','_presenter_timer','_tone_timer','_ddns_timer','relay_title_timer','_update_timer','_duration_refresh_timer'):
        getattr(w,timer).stop()
    encoder_manager.stop_auto_connect()
    lock=threading.Lock(); audio=[]
    class Sink:
        id='fixture';is_connected=True;processed=True;volume=100;auto_connect=False;send_metadata=False
        _op_lock=threading.RLock()
        def send_audio(self,pcm,*a,**kw):
            with lock: audio.append(pcm[:,0].copy())
        def disconnect(self,*a,**kw): pass
    from server import integrated_server
    sink=Sink(); sink.server_type='Servidor Integrado'; sink.send_metadata=True
    without_metadata=Sink(); without_metadata.id='metadata-disabled'
    without_metadata.server_type='Servidor Integrado'
    without_metadata.send_audio=lambda *_args,**_kwargs: None
    encoder_manager.encoders=[sink,without_metadata]
    encoder_manager.send_audio=lambda wet,**kw:sink.send_audio(wet)
    metadata=[]
    encoder_manager.last_music_title=''
    integrated_server.update_metadata=lambda enc,title: metadata.append((fake_now[0],enc.id,title))
    fs=e.master_bus.sample_rate
    fake_now=[dt.datetime(2026,12,14,11,59,59)]
    m.native_clock.now=lambda:fake_now[0]
    try:
        duration, frequency = .8, 750
        path = root / 'programa.wav'
        tone = .25*np.sin(2*np.pi*frequency*np.arange(round(fs*duration))/fs)
        sf.write(path,np.column_stack((tone,tone)),fs)
        payload = path.read_bytes()
        calls = []
        media_requests = [True]
        class HTTP(BaseHTTPRequestHandler):
            def do_GET(self):
                calls.append(self.path)
                if self.path == '/programa.xml':
                    body = b'<rss version="2.0"><channel><title>Lab</title><item><enclosure url="/programa.wav" type="audio/wav"/></item></channel></rss>'
                elif self.path == '/programa.wav' and media_requests[0]:
                    body = payload
                else:
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header('Content-Length',str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            def log_message(self,*_): pass
        with ThreadingHTTPServer(('127.0.0.1',0),HTTP) as server:
            server.timeout = .05
            worker = threading.Thread(target=server.serve_forever,daemon=True)
            worker.start()
            try:
                feed = f'http://127.0.0.1:{server.server_port}/programa.xml'
                e.fade_settings['enabled']=False;e.time_fades['enabled']=False;e.time_announcement_enabled=False;e.toks_settings['enabled']=False
                w.list_tracks.clear()
                e.scheduled_events=[];e.informativo_events=[]
                e.system_settings['enlatados']=dict(programmes=[dict(name='RSS de ensayo',id='rss',source='podcasts',
                    podcast=feed,podcast_download=True,immediate=True,
                    schedule_groups=[dict(weekdays=[1],hours='12',minutes='0',seconds='0')])],exclusions={})
                def pump(seconds,done=lambda:False):
                    until=time.monotonic()+seconds
                    while time.monotonic()<until:
                        app.processEvents()
                        if done(): return
                        time.sleep(.005)
                pump(.6)
                with lock: audio.clear()
                w._prefetch_event_podcasts()
                cache_dir=Path(m.DATA_DIR)/'podcasts'
                cache=lambda:list(cache_dir.glob('*.wav'))
                pump(4,lambda:bool(cache()) and not w._podcast_inflight)
                pump(.2)
                assert [p.read_bytes() for p in cache()]==[payload],calls
                assert calls==['/programa.xml','/programa.wav'],calls
                assert metadata==[],metadata
                with lock:
                    assert audio and np.max(np.abs(np.concatenate(audio)))<.01,'la precarga no debe reproducir'
                    audio.clear()
                media_requests[0]=False
                w._on_clock_tick()
                fake_now[0]=dt.datetime(2026,12,14,12,0)
                w._on_clock_tick()
                pump(2.1)
                with lock:
                    pcm=np.concatenate(audio)
                width=round(fs*.02)
                signal=pcm[:len(pcm)//width*width].reshape(-1,width)
                angle=2*np.pi*frequency*np.arange(width)/fs
                amplitude=np.hypot(signal@np.sin(angle),signal@np.cos(angle))*2/width
                audible=np.count_nonzero(amplitude>.08)*width/fs
                assert duration-.06<=audible<=duration+.04,audible
                assert calls.count('/programa.wav')==1,calls
                assert metadata==[(fake_now[0],sink.id,'RSS de ensayo')],metadata
                print('PASS PCM RSS Enlatados: precarga íntegra y reproducción local sin segundo acceso al audio',audible,flush=True)
                library = root/'biblioteca'
                nested = library/'nivel uno'/'nivel dos'/'único.wav'
                nested.parent.mkdir(parents=True)
                nested_tone = .25*np.sin(2*np.pi*1250*np.arange(round(fs*.64))/fs)
                sf.write(nested,np.column_stack((nested_tone,nested_tone)),fs)
                e.system_settings['enlatados']=dict(programmes=[dict(name='Carpeta de ensayo',id='nested',source='folder',
                    folder=str(library),folder_mode='random',immediate=True,
                    schedule_groups=[dict(weekdays=[1],hours='12',minutes='1',seconds='0')])],exclusions={})
                with lock: audio.clear()
                fake_now[0]=dt.datetime(2026,12,14,12,1)
                w._on_clock_tick()
                pump(1.4)
                with lock: pcm=np.concatenate(audio)
                signal=pcm[:len(pcm)//width*width].reshape(-1,width)
                angle=2*np.pi*1250*np.arange(width)/fs
                amplitude=np.hypot(signal@np.sin(angle),signal@np.cos(angle))*2/width
                audible=np.count_nonzero(amplitude>.08)*width/fs
                assert .58<=audible<=.68,audible
                print('PASS PCM carpeta aleatoria Enlatados: un solo archivo dos niveles por debajo',audible,flush=True)
                assert metadata[-1]==(fake_now[0],sink.id,'Carpeta de ensayo'),metadata
                assert [(identifier,name) for _,identifier,name in metadata]==[(sink.id,'RSS de ensayo'),(sink.id,'Carpeta de ensayo')],metadata
                nested.unlink()
                e.system_settings['enlatados']['programmes'][0]['schedule_groups'][0]['minutes']='2'
                fake_now[0]=dt.datetime(2026,12,14,12,2)
                w._on_clock_tick();pump(.5)
                assert [(identifier,name) for _,identifier,name in metadata]==[(sink.id,'RSS de ensayo'),(sink.id,'Carpeta de ensayo')],metadata
                print('PASS metadatos Enlatados: nombres del programa al sonar, sin precarga, pase fallido ni encoder desactivado',flush=True)
            finally:
                server.shutdown()
                worker.join(timeout=2)
    finally:
        encoder_manager.encoders=[];encoder_manager.stop_auto_connect();e.shutdown()
