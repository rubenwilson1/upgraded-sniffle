"""Isolated scheduler and encoder bench for two different HTTP relays."""
import datetime as dt
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
import logging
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
assert mode in ('baseline', 'normal', 'high', 'detector', 'immediate', 'manual', 'expiry', 'priority', 'fifo', 'tone-tail')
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
    e.system_settings['publicidad_enabled'] = False
    e.informativo_events = []
    e.scheduled_events = []
    root = Path(tmp)
    media = root / 'episodes'
    media.mkdir()
    for path, tone, duration in ((root/'stream.wav', 317, 20), (media/'hour.wav', 953, .6)):
        x = (.23 * np.sin(2*np.pi*tone*np.arange(round(duration*fs))/fs)).astype(np.float32)
        sf.write(path, np.repeat(x[:,None], 2, axis=1), fs)
    payload_a = (root/'stream.wav').read_bytes()
    alt = (.23*np.sin(2*np.pi*953*np.arange(round(20*fs))/fs)).astype(np.float32)
    sf.write(root/'alternate.wav', np.repeat(alt[:,None], 2, axis=1), fs)
    payload_b = (root/'alternate.wav').read_bytes()
    requests = []
    class HttpAudio(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append(self.path)
            payload = payload_b if self.path in ("/second.wav", "/third.wav") else payload_a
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
    m.native_clock.offset_us = lambda: 0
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
                                        immediate=True, _manual_dispatch=True, dtmf_enabled=mode=='detector', dtmf_code='9'))
        for _ in range(60):
            pump(.05)
            if w.relay_live and w.relay.ready.is_set():
                break
        baseline = time.monotonic()
        pump(.4)
        assert w.relay_live and (w.relay.detector is not None) == (mode == "detector") and tones(baseline)[0] >= 10
        proc = w.relay.process
        clock[0] = dt.datetime(2026, 12, 14, 12, 0, 0)
        ev = dict(name='Segundo origen', action='Iniciar retransmisión',
                  param=url.replace('/air.wav','/second.wav'), kind='Normal', immediate=mode=='immediate',
                  priority='Alta' if mode=='high' else 'Baja', wait_seconds=10 if mode=='expiry' else 0,
                  schedules=[dict(days=[clock[0].weekday()], time='12:00:00')])
        e.scheduled_events = [ev]
        if mode in ('priority', 'fifo'):
            third = dict(ev, name='Tercer origen', param=url.replace('/air.wav','/third.wav'))
            if mode == 'priority':
                third.update(priority='Alta', schedules=[dict(days=[clock[0].weekday()], time='12:00:01')])
            e.scheduled_events.append(third)
        dispatch = time.monotonic()
        w._on_clock_tick()
        if mode == 'priority':
            clock[0] += dt.timedelta(seconds=1)
            w._on_clock_tick()
        pump(1.)
        during = tones(dispatch)
        expected = {'priority': ['Tercer origen', 'Segundo origen'], 'fifo': ['Segundo origen', 'Tercer origen']}
        result = dict(mode=mode, queue=[x['name'] for x in w._pending_scheduled_events],
                      requests=requests[:], pcm=during, same_process=w.relay.process is proc)
        if mode in ('baseline','immediate'):
            assert result['queue'] == [] and result['requests'] == ['/air.wav','/second.wav'], result
            assert not result['same_process'] and during[1] > 6, result
        else:
            assert result['queue'] == expected.get(mode, ['Segundo origen']), result
            assert result['requests'] == ['/air.wav'], result
            assert result['same_process'] and during[0] > 18 and during[1] == 0, result
            pending = w._pending_scheduled_events
            if mode == 'manual':
                w._run_first_pending(require_focus=False)
                pump(.95)
                assert requests == ['/air.wav', '/second.wav'] and not pending, (requests, list(pending))
            else:
                if mode == 'expiry':
                    pending[0]['_queued_at'] -= 11
                elif mode == 'tone-tail':
                    before = pending[0]['_queued_at']
                    w._execute_scheduled_event(dict(pending.popleft(), _queue_dispatch=True))
                    assert len(pending) == 1 and pending[0]['_queued_at'] == before
                    w._dtmf_active = True
                    w.relay.local_break.set()
                    w._dtmf_next()
                    pump(.2)
                    assert not w._dtmf_active and not w.relay.local_break.is_set() and len(pending) == 1
                    assert w.relay_live and requests == ['/air.wav']
                # A real operator stop frees the URL. Let only the ordinary clock
                # drain the queued action, including the no-start expiry case.
                w.relay.stop_stream()
                for _ in range(35):
                    pump(.04)
                    if not w.relay_live:
                        break
                assert not w.relay_live
                clock[0] += dt.timedelta(seconds=1)
                after = time.monotonic()
                w._on_clock_tick()
                pump(.95)
                if mode == 'expiry':
                    assert requests == ['/air.wav'] and not pending and not w.relay_live, requests
                    assert tones(after)[1] == 0
                else:
                    assert requests == ['/air.wav', '/third.wav' if mode == 'priority' else '/second.wav'], requests
                    assert len(pending) == (1 if mode in ('priority', 'fifo') else 0), list(pending)
                    assert w.relay_live and tones(after)[1] > 6
                    w._on_clock_tick()
                    pump(.2)
                    assert len(requests) == 2, requests
        print('PASS cola URL', result, 'after', requests, flush=True)
    finally:
        w.relay.stop_stream()
        encoder_manager.encoders=[]
        e.shutdown()
        http.shutdown()
        http.server_close()
        thread.join(1)
        logging.shutdown()
