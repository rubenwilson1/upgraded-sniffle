"""Capture the real encoder mix of simultaneous music, cart and mic ducking."""
import json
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
assert mode in ('native', 'fallback')
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
with tempfile.TemporaryDirectory(prefix='srb-cart-pcm-', ignore_cleanup_errors=True) as tmp:
    os.environ.update(LOCALAPPDATA=tmp, APPDATA=tmp, SRB_MAIN_DATA_DIR=tmp)
    sys.argv[:] = [sys.argv[0], '--profile', 'CartPCM']
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager, '_init_speech', lambda _: None):
        import main_app as m
    import native_mixer
    from stream_encoder import encoder_manager
    sys.excepthook = sys.__excepthook__
    for name in ('_startup_services', '_start_configured_remote_server', '_start_remote_services', '_check_updates'):
        setattr(m.RadioAutomationMainWindow, name, lambda *_: None)
    if mode == 'fallback':
        m.NativeCycleDriver = m.NativeEngine = m.NativeRemoteMix = None
        m.NativeBusQueue.open = classmethod(lambda cls, *args: None)
    elif sys.platform != 'win32':
        m.NativeBusQueue.open = classmethod(lambda cls, frames, cap: cls(native_mixer._lib, frames, cap))
    m.sd.query_devices = lambda *_, **__: []
    m.accessibility.speak_player = lambda *_, **__: None
    app = QApplication([])
    w = m.RadioAutomationMainWindow()
    e, cfg = w.audio_engine, m.audio_config
    bus = e.master_bus
    for name in ('clock_timer', '_presenter_timer', '_tone_timer', '_ddns_timer', 'relay_title_timer', '_update_timer', '_duration_refresh_timer'):
        getattr(w, name).stop()
    e.time_announcement_enabled = False
    e.toks_settings['enabled'] = False
    e.scheduled_events = []
    e.fade_settings.update(enabled=True, curve='linear', trim_silence=False, **{'in': .16, 'out': .24, 'overlap': .24})
    cfg.sintonias_volume = cfg.principal_volume = 100
    cfg.ducking_voice_enabled = True
    cfg.ducking_voice_sources = ['mic_1']
    cfg.ducking_voice_threshold_db = -35
    cfg.ducking_voice_pct = 35
    cfg.ducking_voice_down_ms = cfg.ducking_voice_up_ms = 45
    cfg.ducking_voice_hold_ms = 40
    cfg.mic1_active = False
    encoder_manager.stop_auto_connect()
    fs = bus.sample_rate
    chunks = []
    lock = threading.Lock()

    class Sink:
        _op_lock = threading.RLock()
        id = 'cart_pulse_proof'
        is_connected = processed = True
        auto_connect = send_metadata = False
        volume = 100

        def send_audio(self, block, *_, **__):
            with lock:
                chunks.append(block[:, 0].copy())

        def disconnect(self, *_, **__):
            pass

    sink = Sink()
    encoder_manager.encoders = [sink]
    encoder_manager.send_audio = lambda wet, **_: sink.send_audio(wet)
    freqs = (317, 683, 1031)
    paths = [Path(tmp) / (name + '.wav') for name in ('principal', 'sintonia', 'siguiente')]
    for path, hz, length in zip(paths, freqs, (13, 2.0, 4)):
        y = .21 * np.sin(2 * np.pi * hz * np.arange(round(fs * length)) / fs)
        sf.write(path, np.column_stack((y, y)), fs)
    w.list_tracks.clear()
    for path in (paths[0], paths[2]):
        w.list_tracks.add_track_path(str(path))
    queued = [(1, str(paths[2]))]
    w._priority_queue = queued.copy()
    w.list_tracks.setCurrentRow(0)

    mic_i = 0
    def pump(seconds, mic=False):
        global mic_i
        until = time.monotonic() + seconds
        next_feed = time.monotonic()
        cfg.mic1_active = mic
        while time.monotonic() < until:
            app.processEvents()
            if mic and time.monotonic() >= next_feed:
                y = (.10 * np.sin(2*np.pi*1517*(mic_i + np.arange(bus.block_size))/fs)).astype(np.float32)
                bus.submit_audio('mic_1', np.column_stack((y, y)), fs)
                mic_i += bus.block_size
                next_feed += bus.block_size/fs
            time.sleep(.003)

    def mark():
        with lock:
            return len(chunks)

    def measure(begin, end=None):
        with lock:
            y = np.concatenate(chunks[begin:end])
        n = round(.02 * fs)
        t = np.arange(n) / fs
        template = np.array([fn(2*np.pi*f*t) for f in (*freqs, 1517) for fn in (np.sin, np.cos)]).T
        return np.linalg.norm((y[:len(y)//n*n].reshape(-1,n) @ np.linalg.pinv(template).T).reshape(-1,4,2), axis=2)

    def play(*, repeat=False, duck=False):
        w._play_sintonia_slot(dict(path=str(paths[1]), repeat=repeat, follow_duck=duck))

    def window(seconds, *, mic=False):
        a = mark()
        pump(seconds, mic)
        return measure(a)

    try:
        w._play_deck(1)
        pump(.7)
        base = np.median(window(.20), axis=0)[0]
        assert base > .12, base
        token = e.player_principal._play_token
        if mode == 'native':
            assert bus._ndriver is not None, 'Native mixing driver did not start'
        results = {}
        for follow in (False, True):
            start = mark()
            play(duck=follow)
            pump(.45)
            quiet = window(.25)
            pump(.24, mic=True)
            speech = window(.35, mic=True)
            # Mic signal and music ducked both times. Cart follows only when opted in.
            q = np.median(quiet, axis=0)
            v = np.median(speech, axis=0)
            music_ratio, cart_ratio = v[:2] / q[:2]
            assert q[0] > base*.93 and q[1] > .12 and v[3] > .035, (q, v)
            assert .25 < music_ratio < .49, (follow, q, v)
            assert (.25 < cart_ratio < .49) if follow else (.90 < cart_ratio < 1.10), (follow, q, v)
            up_to_end = mark()
            start_ramp = measure(start, up_to_end)[:20, 1]
            assert 4 <= np.count_nonzero((start_ramp > .028) & (start_ramp < q[1]*.90)) <= 11, start_ramp
            assert e.player_principal._play_token == token and w._priority_queue == queued
            pump(.90)
            end = measure(up_to_end)
            assert np.count_nonzero((end[:,1] > .028) & (end[:,1] < q[1]*.90)) >= 7, end[:,1]
            assert np.median(end[-10:,1]) < .02, end[-10:,1]
            assert not e.player_sintonias.is_playing
            results[str(follow)] = [round(float(music_ratio), 2), round(float(cart_ratio), 2)]
        cart = {'path': str(paths[1]), 'repeat': True}
        w._sintonia_pages[0]['slots'][0] = cart.copy()
        w._sintonia_pages[1]['slots'][0] = cart.copy()
        w._sintonia_page = 0
        w._play_sintonia(0)
        first = e.player_sintonias._play_token
        pump(2.45)
        repeated = measure(mark()-12)
        assert e.player_sintonias._play_token > first and np.median(repeated[:,1]) > .12, repeated
        w._play_sintonia(0)  # Second press stops even after the slot has looped.
        pump(.35)
        stopped = window(.25)
        assert np.max(stopped[:,1]) < .02 and np.min(stopped[:,0]) > base*.9, stopped
        assert e.player_principal._play_token == token and w._priority_queue == queued
        w._play_sintonia(0)  # Third press starts again.
        pump(.40)
        assert np.median(window(.12)[:,1]) > .12
        w._sintonia_page = 1
        w._play_sintonia(0)  # The same key on another page starts that slot, even for identical audio.
        assert w._cart_sintonias_switch_pending
        w._play_sintonia(0)  # Cancel during the source-only outgoing fade; it must not restart later.
        pump(.40)
        stopped = window(.22)
        assert np.max(stopped[:,1]) < .02 and np.min(stopped[:,0]) > base*.9, stopped
        assert e.player_principal._play_token == token and w._priority_queue == queued
        w._next_track_deck(1)
        pump(.65)
        incoming = window(.22)
        assert np.median(incoming[:,2]) > .12 and not w._priority_queue, incoming
        print(json.dumps({'proof': 'cartuchera-independiente', 'mode': mode, 'ratios_music_cart': results,
                          'repeat_stop_fades': True, 'same_shortcut_toggles': True, 'principal_queue': 'unchanged until Principal advances'}), flush=True)
    finally:
        encoder_manager.encoders = []
        e.shutdown()
