"""Loopback RSS and PCM proof for global and per-feed fades, no station IO."""
from functools import partial
import http.server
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

mode = sys.argv[1]
assert mode in ('live-feed', 'live-global', 'download-feed')
with tempfile.TemporaryDirectory(prefix='srb-podcast-fades-', ignore_cleanup_errors=True) as tmp:
    root = Path(tmp)
    os.environ.update(LOCALAPPDATA=tmp, APPDATA=tmp, SRB_MAIN_DATA_DIR=tmp)
    sys.argv[:] = [sys.argv[0], '--profile', 'PodcastFadeLab']
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager, '_init_speech', lambda _: None):
        import main_app as m
    sys.excepthook = sys.__excepthook__
    import native_mixer
    from stream_encoder import encoder_manager
    for k in ('_startup_services','_start_configured_remote_server','_start_remote_services','_check_updates'):
        setattr(m.RadioAutomationMainWindow, k, lambda *_, **__: None)
    if sys.platform != 'win32':
        m.NativeBusQueue.open = classmethod(lambda cls, frames, cap: cls(native_mixer._lib, frames, cap))
    m.sd.query_devices = lambda *_, **__: []
    m._probe_remote_mp3_duration = lambda *_: None
    m.accessibility.speak_player = lambda *_, **__: None
    app = QApplication([]); window = m.RadioAutomationMainWindow(); engine = window.audio_engine
    for name in ('clock_timer','_presenter_timer','_tone_timer'):
        getattr(window, name).stop()
    encoder_manager.stop_auto_connect()
    fs = engine.master_bus.sample_rate
    dry = []
    lock = threading.Lock()
    class Sink:
        _op_lock = threading.RLock(); id = 'fixture'; is_connected = True; processed = True
        volume = 100; auto_connect = False; send_metadata = False
        def send_audio(self, block, *_, **__):
            with lock:
                dry.append((time.monotonic(), block[:,0].copy()))
        def disconnect(self, *_, **__):
            pass
    for name, hz, span in (('station.wav',317,8),('episode.wav',1031,.80)):
        t = np.arange(round(fs*span))/fs
        x = .25*np.sin(2*np.pi*hz*t)
        sf.write(root/name,np.column_stack((x,x)),fs)
    episode_begin = []
    class Handler(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *_):
            pass
        def do_GET(self):
            if self.path == '/episode.wav':
                episode_begin.append(time.monotonic())
                time.sleep(.15)  # readiness cannot cut the programme while a feed is warming
            return super().do_GET()
    server = http.server.ThreadingHTTPServer(('127.0.0.1',0),partial(Handler,directory=root))
    server_thread = threading.Thread(target=server.serve_forever, daemon=True); server_thread.start()
    base = f'http://127.0.0.1:{server.server_port}'
    (root/'feed.xml').write_text(f'<rss><channel><item><enclosure url="{base}/episode.wav" type="audio/wav"/></item></channel></rss>',encoding='utf8')
    feed = base+'/feed.xml'
    global_fades = {'enabled':True,'in':.23,'out':.24,'overlap':0,'trim_silence':False}
    engine.fade_settings.update(global_fades)
    engine.folder_fades = [dict(folder=str(Path(m.DATA_DIR)/'podcasts'), enabled=False, recursive=True, type='Otros contenidos')]
    engine.podcast_fades = [] if mode=='live-global' else [{'name':'Feed de prueba','url':feed,'enabled':True,'in':.10,'out':.12,'curve':'linear'}]
    sink = Sink(); encoder_manager.encoders = [sink]
    encoder_manager.send_audio = lambda wet, **kw: sink.send_audio(wet)
    def process(seconds):
        end = time.monotonic()+seconds
        while time.monotonic()<end:
            app.processEvents(); time.sleep(.004)
    try:
        window._playlist_replace([str(root/'station.wav')], None, window.deck_principal_list, announce=False)
        window.list_tracks.setCurrentRow(0)
        window._play_deck(1)
        process(.5)
        event = dict(name='Boletín por RSS de prueba', action='Reproducir podcast (RSS)', param=feed,
                     kind='Normal', immediate=True, podcast_download=mode=='download-feed', _informativo_due=True)
        window._execute_scheduled_event(event)
        process(2.0)
        assert window._get_playlist_items() == [str(root/'station.wav')], window._get_playlist_items()
        with lock:
            audio = np.concatenate([chunk for _,chunk in dry])
            initial = [chunk for at,chunk in dry if episode_begin and episode_begin[0]+.035 < at < episode_begin[0]+.115]
        assert initial and any(np.max(np.abs(chunk))>.1 for chunk in initial)
        n = round(fs*.01); t = np.arange(n)/fs
        basis = np.array([fn(2*np.pi*f*t) for f in (317,1031) for fn in (np.sin,np.cos)]).T
        fits = audio[:len(audio)//n*n].reshape(-1,n) @ np.linalg.pinv(basis).T
        envelope = np.linalg.norm(fits.reshape(-1,2,2),axis=2)[:,1]
        indices = np.flatnonzero(envelope > .01)
        assert len(indices)>65 and indices[-1]-indices[0]<90
        mid = float(np.max(envelope))
        attack = float(np.mean(envelope[indices[0]+2:indices[0]+8])/mid)
        release = float(np.mean(envelope[indices[-1]-8:indices[-1]-2])/mid)
        limit = .34 if mode=='live-global' else .68
        assert .20 < mid < .30 and .06 < attack < limit and .06 < release < limit, (mid,attack,release)
        if mode!='live-global':
            assert attack>.26 and release>.26, (attack,release)
        print('PASS Podcast',mode,'ataque',round(attack,3),'salida',round(release,3),'sin cortar música mientras prepara el episodio',flush=True)
    finally:
        server.shutdown(); server.server_close(); encoder_manager.encoders=[]; engine.shutdown()
