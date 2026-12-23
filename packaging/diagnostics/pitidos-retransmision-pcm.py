"""Normal and superposed pips with HTTP relay, measured at Master 1 and encoder."""
import argparse
import datetime as dt
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import logging
import os
from pathlib import Path
import queue
import sys
import tempfile
import threading
import time
from unittest.mock import patch

import numpy as np
import soundfile as sf
from PySide6.QtWidgets import QApplication


def test(case, root, *, fade_stop=False):
    os.environ.update(LOCALAPPDATA=str(root), APPDATA=str(root), SRB_MAIN_DATA_DIR=str(root))
    sys.argv[:] = [sys.argv[0], '--profile', 'LaboratorioLocucionRetransmision']
    sys.path.insert(0, os.environ.get('SRB_TEST_SOURCE', str(Path(__file__).resolve().parents[2])))
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager, '_init_speech', lambda _: None):
        import main_app as m
    import native_mixer
    from stream_encoder import encoder_manager
    for name in ('_startup_services', '_start_configured_remote_server', '_start_remote_services', '_check_updates'):
        setattr(m.RadioAutomationMainWindow, name, lambda *_, **__: None)
    if sys.platform != 'win32':
        m.NativeBusQueue.open = classmethod(lambda cls, frames, cap: cls(native_mixer._lib, frames, cap))
    sys.excepthook = sys.__excepthook__
    m.sd.query_devices = lambda *_, **__: []
    m.accessibility.speak_player = lambda *_, **__: None
    app = QApplication([])
    window = m.RadioAutomationMainWindow()
    engine = window.audio_engine
    for name in ('clock_timer', '_presenter_timer', '_tone_timer', '_ddns_timer', 'relay_title_timer', '_update_timer', '_duration_refresh_timer'):
        getattr(window, name).stop()
    encoder_manager.stop_auto_connect()
    engine.system_settings['publicidad_enabled'] = False
    engine.informativo_events = []
    engine.fade_settings['enabled'] = False
    bus = engine.master_bus
    fs = bus.sample_rate
    clock_time = dt.datetime(2026, 12, 23, 20, 30)
    pips_time = clock_time - dt.timedelta(seconds=5)
    with_pips = case in ('after-pips', 'pips-only', 'pips-overlay', 'pips-collision', 'pips-collision-overlay', 'pips-collision-voice', 'pips-replacement', 'pips-detector')
    excluded = case in ('excluded', 'pips-only', 'pips-overlay', 'pips-collision', 'pips-collision-overlay', 'pips-replacement', 'pips-detector')
    candidate = os.environ.get('SRB_EXPECT_FULL_PIPS') == '1'
    expires = candidate and case in ('cut', 'after-pips', 'replacement', 'pips-only')
    first_due = (pips_time if with_pips else clock_time) - dt.timedelta(seconds=7 if fade_stop else 2)
    clock = [first_due - dt.timedelta(seconds=1)]
    m.native_clock.now = lambda: clock[0]
    m.native_clock.offset_us = lambda: 0
    engine.time_announcement_enabled = True
    engine.automatic_time_minutes = [30]
    engine.automatic_time_exclusions = ([dict(days=[clock_time.weekday()], schedules=[[20, 30]])] if excluded else [])
    engine.toks_settings.update(enabled=with_pips, half=True, hour=True, fade_stop=fade_stop, previous_fade_duration=4., volume=20)
    if case in ('pips-overlay', 'pips-collision-overlay'):
        engine.toks_settings['exclusions'] = [dict(days=[clock_time.weekday()], schedules=[[20, 29]], mode='Reproducir en superposición')]
    voice = root / 'locucion.wav'
    def tone(freq, secs):
        return np.repeat((.26 * np.sin(2 * np.pi * freq * np.arange(round(secs * fs)) / fs))[:, None], 2, axis=1).astype(np.float32)
    sf.write(voice, tone(683, .55), fs)
    window._find_time_announcement = lambda *_: str(voice)
    stream = io.BytesIO()
    sf.write(stream, tone(317, 24), fs, format='WAV')
    audio = stream.getvalue()
    stream_alt = io.BytesIO()
    sf.write(stream_alt, tone(461, 24), fs, format='WAV')
    alternate = stream_alt.getvalue()
    requests = []

    class Source(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append(self.path)
            self.send_response(200)
            self.send_header('Content-Type', 'audio/wav')
            payload = alternate if case == 'pips-replacement' and self.path == '/scheduled.wav' else audio
            self.send_header('Content-Length', str(len(payload)))
            self.end_headers()
            try:
                self.wfile.write(payload)
            except OSError:
                pass
        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(('127.0.0.1', 0), Source)
    http = threading.Thread(target=server.serve_forever, daemon=True)
    http.start()
    url = f'http://127.0.0.1:{server.server_port}'
    def event(name, action, at, param='', **kw):
        return dict(name=name, action=action, param=param, kind='Normal', immediate=True,
                    schedules=[dict(days=[at.weekday()], time=at.time().isoformat())], **kw)
    def start(name, at, suffix, **kw):
        return event(name, 'Iniciar retransmisión', at, url + '/' + suffix, **kw)
    initially_live = case not in ('due', 'pips-collision', 'pips-collision-overlay', 'pips-collision-voice')
    engine.scheduled_events = ([start('Origen inicial del banco', first_due, 'original.wav',
                                      dtmf_enabled=case in ('detector','pips-detector'), dtmf_code='9')] if initially_live else [])
    if case in ('replacement', 'due', 'pips-collision', 'pips-collision-overlay', 'pips-collision-voice', 'pips-replacement'):
        engine.scheduled_events.append(start('Origen que vence', pips_time if case in ('pips-replacement','pips-collision','pips-collision-overlay','pips-collision-voice') else clock_time, 'scheduled.wav'))
    master, encoded = [], []
    lock = threading.Lock()
    m.audio_config.principal_enabled = True
    m.audio_config.principal_device_id = -1
    physical = m.NativeBusQueue.open(bus.block_size, 100)
    assert physical is not None
    bus._physical_queues['principal'] = physical

    class EncoderSink:
        _op_lock = threading.RLock()
        id = 'fixture'
        volume = 100
        processed = True
        is_connected = True
        auto_connect = False
        send_metadata = False
        def send_audio(self, block, *_, **__):
            with lock:
                encoded.append(block[:, 0].copy())
        def disconnect(self, *_, **__):
            pass

    sink = EncoderSink()
    encoder_manager.encoders = [sink]
    encoder_manager.send_audio = lambda wet, **_: sink.send_audio(wet)
    launched = []
    original_start = window.relay.start_stream
    def traced_start(param, device):
        launched.append((param, clock[0], window._automatic_time_is_playing()))
        return original_start(param, device)
    window.relay.start_stream = traced_start

    def pump(seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            app.processEvents()
            while True:
                try:
                    block = physical.get_nowait()
                except queue.Empty:
                    break
                if block is not None:
                    master.append(block[:, 0].copy())
            time.sleep(.004)

    def tick(at):
        clock[0] = at
        window._on_clock_tick()

    try:
        window.show()
        pump(.4)
        tick(clock[0]); tick(first_due)
        if initially_live:
            for _ in range(16):
                pump(.25)
                if window.relay_live and window.relay.ready.is_set():
                    break
            assert window.relay_live and window.relay.ready.is_set()
            first_process = window.relay.process
            assert first_process is not None and requests == ['/original.wav']
        pump(.4)
        anchor = pips_time if with_pips else clock_time
        if fade_stop:
            deadline = bus.toks_fade_deadline
            assert deadline and bus.toks_fade_duration == 4. and window.relay_live
            wait = deadline - time.monotonic()
            assert 0.5 < wait <= 8, wait
            pump(wait)
            assert window.relay_live and window.relay.process is first_process
        queued_during_voice = None
        for step in range(45 if with_pips else 18):
            tick(anchor + dt.timedelta(milliseconds=200 * step))
            if clock[0] == clock_time and case in ('replacement', 'due'):
                queued_during_voice = bool(window._protected_hourly_in_progress() and
                                           any(ev['name'] == 'Origen que vence' for ev in window._pending_scheduled_events))
            pump(.19)
        if case in ('replacement', 'due'):
            assert queued_during_voice and len(launched) == (2 if case == 'replacement' else 1)
            assert launched[-1][1] > clock_time and not launched[-1][2] and window.relay_live
            assert requests == (['/original.wav', '/scheduled.wav'] if case == 'replacement' else ['/scheduled.wav'])
        elif case == 'pips-replacement' and candidate:
            assert len(launched)==2 and launched[-1][1] >= pips_time + dt.timedelta(seconds=5.4)
            assert window.relay_live and window.relay.process is not first_process and requests == ['/original.wav','/scheduled.wav']
        elif expires:
            assert (not window.relay_live and window.relay.stop_event.is_set()), 'El relé anterior sigue activo tras la señal normal'
            assert requests == ['/original.wav'] and len(launched) == 1
        elif initially_live:
            assert window.relay_live and window.relay.process is first_process and requests == ['/original.wav']

        n = round(fs * .01)
        t = np.arange(n) / fs
        basis = np.array([fn(2 * np.pi * hz * t) for hz in (317, 683, 1000, 461) for fn in (np.sin, np.cos)]).T
        inv = np.linalg.pinv(basis).T
        for name, samples in (('Master 1', master), ('encoder', encoded)):
            pcm = np.concatenate(samples)
            level = np.linalg.norm((pcm[:len(pcm) // n * n].reshape(-1, n) @ inv).reshape(-1, 4, 2), axis=2)
            relay, spoken, pip, newcomer = level.T
            if fade_stop:
                print('Fundido previo activo', name, '4 s', flush=True)
            voice_idx = np.flatnonzero(spoken > .075)
            carrier_idx = np.flatnonzero(relay > .08)
            both = int(np.count_nonzero(relay[voice_idx] > .08)) * 10
            print(name, {'voice_ms': len(voice_idx) * 10, 'relay_ms': len(carrier_idx) * 10, 'simultaneous_ms': both,
                         'pip_ms': int(np.count_nonzero(pip > .025)) * 10}, flush=True)
            assert len(carrier_idx) > 30
            if with_pips:
                pips = np.flatnonzero(pip > .025)
                pulses = [x for x in np.split(pips, np.flatnonzero(np.diff(pips) > 5) + 1) if len(x) > 3]
                timing = [(int(x[0])*10, int(x[-1] - x[0] + 1)*10) for x in pulses]
                print('Pulsos y toma de relevo', timing, carrier_idx[0] * 10, launched, flush=True)
                if candidate and case not in ('pips-collision-overlay','pips-overlay'):
                    assert len(pulses) == 6 and all(80<=d<=130 for _,d in timing[:5]) and 440<=timing[-1][1]<=560
                    assert all(920<=x<=1080 for x in np.diff([t for t,_ in timing]))
                    if case in ('pips-collision','pips-collision-voice'):
                        assert carrier_idx[0] > pulses[-1][-1] and len(launched)==1 and launched[0][1]>=pips_time+dt.timedelta(seconds=5.4)
                    if case in ('pips-only','after-pips'):
                        assert carrier_idx[-1]<=pulses[0][0]+1 and len(launched)==1
                    if fade_stop:
                        boundary = pulses[0][0]
                        assert np.count_nonzero(relay[:boundary] > .23) >= 30
                        assert float(np.percentile(relay[boundary+2:], 95)) < .03
                        assert float(np.median(relay[boundary-35:boundary-10])) < .06
                        print('PASS fundido previo, señal completa y sin recuperación', name, flush=True)
                    if case == 'pips-replacement':
                        new_frames=np.flatnonzero(newcomer>.08)
                        print('Rango relay anterior:',(int(carrier_idx[0])*10,int(carrier_idx[-1])*10),
                              'límite de pips:',(int(pulses[0][0])*10,int(pulses[-1][-1])*10),
                              'primer PCM de la retransmisión programada:',int(new_frames[0])*10,flush=True)
                        assert carrier_idx[0]<pulses[0][0] and carrier_idx[-1]<=pulses[0][0]+1
                        assert new_frames[0]>=pulses[-1][-1]
                    if case == 'pips-detector':
                        assert carrier_idx[0]<pulses[0][0] and carrier_idx[-1]>pulses[-1][-1] and len(launched)==1
                if case == 'pips-collision-overlay':
                    assert len(launched)==1 and launched[0][1]==pips_time
                    assert len(pulses)==6 and int(np.count_nonzero((relay>.08)&(pip>.025)))>=55
                if not candidate and case == 'pips-collision':
                    assert len(pulses)<=1 and len(launched)==1 and launched[0][1]==pips_time
                if not candidate and case == 'pips-only':
                    assert len(pulses)==6 and carrier_idx[0]<pulses[0][0] and carrier_idx[-1]>pulses[-1][-1]
            if case == 'baseline':
                assert len(voice_idx) >= 52 and both >= 480
            elif excluded or case == 'detector':
                assert not len(voice_idx)
            else:
                assert len(voice_idx) >= 52 and both <= 20 and not np.any(relay[voice_idx[2:-2]] > .08)
                if case in ('due', 'pips-collision-voice', 'pips-replacement', 'pips-detector'):
                    assert carrier_idx[0] > voice_idx[-1]
                elif case == 'replacement':
                    assert carrier_idx[0] < voice_idx[0] and carrier_idx[-1] > voice_idx[-1]
                else:
                    assert carrier_idx[0] < voice_idx[0] and carrier_idx[-1] <= voice_idx[0] + 2
        if case in ('cut', 'after-pips') or (case == 'pips-only' and expires):
            replay = clock_time + dt.timedelta(seconds=10)
            engine.scheduled_events.append(start('Vuelta programada', replay, 'replay.wav'))
            tick(replay)
            for _ in range(16):
                pump(.25)
                if window.relay_live and window.relay.ready.is_set():
                    break
            assert window.relay_live and window.relay.ready.is_set()
            assert requests == ['/original.wav', '/replay.wav'] and len(launched) == 2
    finally:
        encoder_manager.encoders = []
        engine.shutdown()
        server.shutdown()
        server.server_close()
        http.join(2)
        logging.shutdown()


if __name__ == '__main__':
    if hasattr(sys.stderr, 'reconfigure'):
        sys.stderr.reconfigure(encoding='utf-8')
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('case', choices=('baseline', 'cut', 'after-pips', 'excluded', 'detector', 'due', 'replacement',
                                    'pips-only', 'pips-overlay', 'pips-collision', 'pips-collision-overlay', 'pips-collision-voice', 'pips-replacement', 'pips-detector'))
    p.add_argument('--fade-stop', action='store_true', help='exercise normal pips with the preceding four-second fade')
    args = p.parse_args()
    if args.fade_stop and args.case != 'pips-only':
        p.error('--fade-stop requires pips-only')
    with tempfile.TemporaryDirectory(prefix='srb-hourly-relay-', ignore_cleanup_errors=True) as temp:
        test(args.case, Path(temp), fade_stop=args.fade_stop)
