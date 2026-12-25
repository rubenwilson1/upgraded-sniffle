"""Real encoder PCM: delayed canned show must not interrupt a live URL."""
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

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
mode = sys.argv[1]
source = Path(os.environ.get('SRB_TRIAL_ROOT') or Path(__file__).resolve().parents[2])
sys.path.insert(0, str(source))
with tempfile.TemporaryDirectory(prefix='srb-retarded-show-', ignore_cleanup_errors=True) as tmp:
    os.environ.update(LOCALAPPDATA=tmp, APPDATA=tmp, SRB_MAIN_DATA_DIR=tmp)
    sys.argv[:] = [sys.argv[0], '--profile', 'ShowRelayLab']
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager, '_init_speech', lambda _: None):
        import main_app as m
    import native_mixer
    from stream_encoder import encoder_manager
    sys.excepthook = sys.__excepthook__
    for name in ('_startup_services', '_start_configured_remote_server', '_start_remote_services', '_check_updates'):
        setattr(m.RadioAutomationMainWindow, name, lambda *_: None)
    if sys.platform != 'win32':
        m.NativeBusQueue.open = classmethod(lambda cls, n, cap: cls(native_mixer._lib, n, cap))
    m.sd.query_devices = lambda *_, **__: []
    m.accessibility.speak_player = lambda *_, **__: None
    app = QApplication([])
    w = m.RadioAutomationMainWindow()
    e = w.audio_engine
    bus = e.master_bus
    fs = bus.sample_rate
    for name in ('clock_timer', '_presenter_timer', '_tone_timer', '_ddns_timer', 'relay_title_timer', '_update_timer', '_duration_refresh_timer'):
        getattr(w, name).stop()
    encoder_manager.stop_auto_connect()
    e.time_announcement_enabled = False
    e.toks_settings['enabled'] = False
    e.fade_settings.update(enabled=False, trim_silence=False)
    e.informativo_events = []
    e.scheduled_events = []
    root = Path(tmp)
    media = root / 'episodes'
    media.mkdir()
    for path, tone, duration in ((root/'stream.wav', 317, 20), (media/'hour.wav', 953, .6)):
        x = (.23 * np.sin(2*np.pi*tone*np.arange(round(duration*fs))/fs)).astype(np.float32)
        sf.write(path, np.repeat(x[:,None], 2, axis=1), fs)
    config = dict(name='Enlatado de laboratorio', id='fixture-show', source='folder', folder=str(media),
                  folder_mode='ordered', folder_order=['hour.wav'], immediate=mode == 'immediate', wait_minutes=3,
                  schedule_groups=[dict(weekdays=[1], hours='12', minutes='00', seconds='00')])
    e.system_settings['enlatados'] = dict(programmes=[config], exclusions={})
    payload = (root/'stream.wav').read_bytes()
    class HttpAudio(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header('Content-Type', 'audio/wav')
            self.send_header('Content-Length', str(len(payload)))
            self.end_headers()
            try:
                self.wfile.write(payload)
            except OSError:
                pass
        def log_message(self, *args):
            pass
    http = ThreadingHTTPServer(('127.0.0.1', 0), HttpAudio)
    thread = threading.Thread(target=http.serve_forever, daemon=True)
    thread.start()
    lock = threading.Lock()
    pcm = []
    class Sink:
        _op_lock = threading.RLock()
        id = 'fixture'
        volume = 100
        processed = False
        is_connected = True
        auto_connect = False
        send_metadata = False
        def send_audio(self, block, *args, **kwargs):
            with lock:
                pcm.append((time.monotonic(), block[:,0].copy()))
        def disconnect(self, *args, **kwargs):
            pass
    sink = Sink()
    encoder_manager.encoders = [sink]
    encoder_manager.send_audio = lambda wet, **_: sink.send_audio(wet)
    clock = [dt.datetime(2026, 12, 14, 11, 59, 59)]
    m.native_clock.now = lambda: clock[0]
    def pump(seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            app.processEvents()
            time.sleep(.004)
    def tones(since):
        with lock:
            chunks = [x for when, x in pcm if when >= since]
        assert len(chunks) > 3, len(chunks)
        width = round(fs*.02)
        x = np.concatenate(chunks)
        x = x[:len(x)//width*width].reshape(-1, width)
        angle = 2*np.pi*np.arange(width)/fs
        model = np.array([f(tone*angle) for tone in (317,953) for f in (np.sin,np.cos)]).T
        fit = np.linalg.norm((x @ np.linalg.pinv(model).T).reshape(-1,2,2), axis=-1)
        return (int((fit[:,0]>.08).sum()), int((fit[:,1]>.08).sum()))
    try:
        url = f'http://127.0.0.1:{http.server_port}/air.wav'
        w._execute_immediate_event(dict(name='URL', action='Iniciar retransmisión', param=url, kind='Normal',
                                        immediate=True, _manual_dispatch=True))
        for _ in range(60):
            pump(.05)
            if w.relay_live and w.relay.ready.is_set():
                break
        baseline = time.monotonic()
        pump(.4)
        assert w.relay_live and w.relay.detector is None and tones(baseline)[0] >= 10
        proc = w.relay.process
        clock[0] = dt.datetime(2026, 12, 14, 12, 0, 0)
        dispatch = time.monotonic()
        w._on_clock_tick()
        pump(.75)
        if mode in ('baseline', 'immediate'):
            during = tones(dispatch)
            assert during[1] >= 22 and not w._pending_scheduled_events, during
            print(f'PASS Enlatado URL {mode}: show audible on live URL at due clock {during}', flush=True)
        else:
            pending = w._pending_scheduled_events
            during = tones(dispatch)
            assert len(pending) == 1 and not pending[0]['immediate'], (list(pending), during)
            assert w.relay_live and w.relay.process is proc and not w.relay.local_break.is_set()
            assert during[0] >= 30 and during[1] == 0, during
            start = time.monotonic()
            if mode == 'expiry':
                pending[0]['_queued_at'] -= 181
                w._check_pending_expiry()
                assert not pending
                pump(.68)
                assert tones(start)[1] == 0 and w.relay_live
            elif mode == 'manual':
                w._run_first_pending(require_focus=False, only_enlatados=True)
                pump(.85)
                assert tones(start)[1] >= 22 and not pending
            elif mode == 'tone':
                from types import SimpleNamespace
                w.relay.detector = SimpleNamespace(process_chunk=lambda *_:False)
                w.relay.tone_action = 'Ejecutar eventos pendientes'
                w._dtmf_break()
                pump(.85)
                w.relay.detector = None
                assert tones(start)[1] >= 22 and not pending
            elif mode == 'wait':
                # A legacy consumer can hold a previously popped delayed event.
                w._execute_scheduled_event(dict(pending.popleft(), _queue_dispatch=True))
                assert len(pending)==1 and not w.relay.local_break.is_set()
                w._dtmf_active = True
                w.relay.local_break.set()
                w._dtmf_next()
                assert not w._dtmf_active and not w.relay.local_break.is_set() and len(pending)==1
                pump(.5)
                assert tones(start)[1] == 0
                w.relay.stop_stream()
                for _ in range(30):
                    pump(.05)
                    if not w.relay_live:
                        break
                assert not w.relay_live
                start = time.monotonic()
                w._on_clock_tick()
                pump(.85)
                assert tones(start)[1] >= 22 and not pending
            else:
                raise ValueError(mode)
            print(f'PASS Enlatado URL {mode}: uninterrupted while waiting {during}; no priority or expiry regression', flush=True)
    finally:
        w.relay.stop_stream()
        encoder_manager.encoders=[]
        e.shutdown()
        http.shutdown()
        http.server_close()
        thread.join(1)
