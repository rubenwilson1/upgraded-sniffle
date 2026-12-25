"""Real advertising/relay dispatch methods, synthetic clock and no audio I/O."""
import ast
from collections import deque
import datetime as dt
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import logging
from pathlib import Path
from queue import Queue
from threading import Event, Thread
import time
from types import SimpleNamespace as NS
import unittest
import wave

import numpy as np

from publicidad_runtime import AdvertisingRuntime


METHODS = ('_publicidad_clock', '_publicidad_queue_due', '_pending_event_dispatch_blocker', '_enlatado_waits_for_live_url',
           '_dispatch_pending_clock_event', '_check_pending_expiry', '_event_wait_expired',
           '_take_explicit_publicidad', '_publicidad_drop_replaced_playback', '_run_first_pending', '_dtmf_break',
           '_queue_pending_events', '_finish_publicidad_manual_relay_break', '_execute_event_action', '_relay_changed', '_release_receivers_for_url_relay')


class LiveRelayAdvertising(unittest.TestCase):
    def setUp(self):
        self.start = dt.datetime(2026, 12, 18, 19, 55)
        self.tick = -10
        self.calls = []
        self.words = []
        tree = ast.parse((Path(__file__).resolve().parents[1] / 'main_app.py').read_text(encoding='utf-8'))
        source = next(c for c in tree.body if isinstance(c, ast.ClassDef) and c.name == 'RadioAutomationMainWindow')
        scope = dict(datetime=dt, logging=logging, play_instead_of_insert=lambda ev: ev,
                     time=NS(monotonic=lambda: 1000 + self.tick, time=lambda: 2000 + self.tick),
                     native_clock=NS(now=self.now),
                     LowMFSequenceDetector=type('MFFixture', (), {}),
                     accessibility=NS(speak_player=lambda msg, **kw: self.words.append(msg)))
        exec(compile(ast.Module(body=[f for f in source.body if isinstance(f, ast.FunctionDef) and f.name in METHODS],
                                type_ignores=[]), '<relay>', 'exec'), scope)
        app = self.app = type('Application', (), {name: scope[name] for name in METHODS if name in scope})()
        self.config = dict(times=[dict(name='Pase 19:55', days='1,2,3,4,5,6,7', time='19:55:00', wait_minutes=5)], block={})
        self.music = NS(is_playing=False, deck_num=1, _play_token=20)
        app.audio_engine = NS(system_settings={'publicidad_enabled': True}, scheduler_paused=False,
                              principal_decks=[self.music], player_sintonias=NS(is_playing=False, deck_num=2, _play_token=34),
                              master_bus=NS(remote_audio=NS(receivers=[]), clear_source=lambda s: self.calls.append(s)))
        app._pending_scheduled_events = deque()
        app._blocked_events = deque()
        app._dtmf_events = deque()
        app._publicidad_fired = set()
        app._publicidad_config = app._publicidad_config_data = lambda: self.config
        app._protected_hourly_in_progress = app._automatic_time_is_playing = app._publicidad_pips_conflict = lambda: False
        app._automatic_remote_busy = lambda: app.relay_live
        app._sort_pending_events_by_priority = app._drop_hourly_fade_out_for_events = lambda: None
        app._dtmf_active = False
        app._event_lock = None
        app.relay_live = True
        app.relay = NS(local_break=Event(), stop_event=Event(), detector=object(), tone_action='Reproducir publicidad',
                       disconnect_close_line=True, tone_line=1)
        app._publicidad_build_block = lambda *args: dict(sequence=[('cuña', 'fixture.wav')])
        app._execute_scheduled_event = lambda ev: self.calls.append(('ad', ev))
        app._set_tone_line = lambda n, x: self.calls.append(('line', n, x))
        app._set_deck_status = app._send_event_metadata = lambda *args: None

    def now(self):
        return self.start + dt.timedelta(seconds=self.tick)

    def test_detected_relay_tone_pauses_only_for_live_pass_then_recovers_same_connection(self):
        app = self.app
        app._publicidad_clock()
        self.tick = 0
        app._publicidad_clock()
        self.assertEqual(app._pending_event_dispatch_blocker(), 'retransmisión en curso')
        self.tick = 299
        other = dict(name='Noticias')
        app._pending_scheduled_events.appendleft(other)
        app._dtmf_break()
        self.assertTrue(app.relay.local_break.is_set())
        self.assertTrue(app.relay_live)
        self.assertFalse(app.relay.stop_event.is_set())
        self.assertEqual([c[0] if isinstance(c, tuple) else c for c in self.calls], ['line', 'relay', 'ad'])
        self.assertEqual(self.calls[-1][1]['_publicidad_scheduled_at'], self.start)
        self.assertEqual(list(app._pending_scheduled_events), [other])
        self.assertTrue(app._finish_publicidad_manual_relay_break())
        self.assertFalse(app.relay.local_break.is_set())
        app._dtmf_break()
        self.assertEqual(self.words[-1], 'No hay publicidad pendiente')
        self.assertEqual(len(self.calls), 3)

    def test_detected_tone_inside_window_can_find_pass_that_missed_one_minute_clock_gate(self):
        app = self.app
        app._publicidad_clock()  # process observed the clock before the scheduled slot
        self.tick = 90
        app._publicidad_clock()
        self.assertEqual(len(app._pending_scheduled_events), 0)
        app._dtmf_break()
        self.assertTrue(app.relay.local_break.is_set())
        self.assertEqual(self.calls[-1][1]['_publicidad_scheduled_at'], self.start)

    def test_tone_on_scheduled_second_before_ui_clock_still_finds_pass(self):
        app = self.app
        app._publicidad_clock()
        self.tick = 0
        app._dtmf_break()
        self.assertTrue(app.relay.local_break.is_set())
        self.assertEqual(self.calls[-1][1]['_publicidad_scheduled_at'], self.start)
        self.assertTrue(app._finish_publicidad_manual_relay_break())
        app._publicidad_clock()
        self.assertFalse(app._pending_scheduled_events)

    def test_late_request_does_not_queue_additional_missed_at_or_future_slots(self):
        app = self.app
        app._publicidad_clock()
        self.config['times'] += [dict(self.config['times'][0], name='Otro', time='19:56:00'),
                                 dict(self.config['times'][0], name='Futuro', time='20:02:00')]
        self.tick = 299
        app._dtmf_break()
        self.assertEqual(self.calls[-1][1]['name'], 'Pase 19:55')
        self.assertFalse(app._pending_scheduled_events)
        self.assertEqual(len(app._publicidad_fired), 1)

    def test_ad_exclusion_at_scheduled_time_is_not_revived_by_tone(self):
        app = self.app
        app._publicidad_clock()
        self.config['block']['exclusions'] = {'hours': [19]}
        self.tick = 301
        self.config['times'][0]['wait_minutes'] = 6
        app._dtmf_break()
        self.assertTrue(app.relay_live)
        self.assertEqual(self.calls, [])
        self.assertFalse(app._publicidad_fired)

    def test_deadline_and_restart_cannot_cut_relay_or_close_line(self):
        for expired, initialized in ((True, True), (False, False)):
            with self.subTest(expired=expired, initialized=initialized):
                app = self.app
                if initialized:
                    self.tick = -10
                    app._publicidad_clock()
                    self.tick = 12
                    app._publicidad_clock()
                else:
                    if hasattr(app, '_publicidad_observed_at'):
                        del app._publicidad_observed_at
                    app._publicidad_fired.clear()
                self.tick = 300 if expired else 100
                app._dtmf_break()
                self.assertEqual(self.words[-1], 'No hay publicidad pendiente')
                self.assertEqual(self.calls, [])
                self.assertFalse(app.relay.local_break.is_set())
                self.assertTrue(app.relay_live)

    def test_unplayable_eligible_pass_does_not_cut_relay_or_close_line(self):
        app = self.app
        self.tick = 0
        app._publicidad_clock()
        app._publicidad_build_block = lambda *args: None
        app._dtmf_break()
        self.assertIn('no tiene cuñas aptas', self.words[-1])
        self.assertEqual(self.calls, [])
        self.assertFalse(app.relay.local_break.is_set())
        self.assertEqual(len(app._pending_scheduled_events), 1)

    def test_retardado_uses_the_finishing_music_token_not_a_fixed_delay(self):
        app = self.app
        app.relay_live = False
        self.music.is_playing = True
        self.tick = 2
        app._publicidad_clock()
        self.assertEqual(app._pending_event_dispatch_blocker(), 'esperando el fin de otra pista')
        self.tick = 56
        app._dispatch_pending_clock_event()
        self.assertEqual(self.calls, [])
        self.music.is_playing = False
        app._dispatch_pending_clock_event()
        self.assertEqual(self.calls[-1][0], 'ad')

    def test_real_pcm_tone_keeps_connection_but_only_resumes_a_live_relay(self):
        from dtmf_detector import DTMFDetector
        from player import find_ffmpeg
        from stream_manager import PersistentURLStreamManager
        if find_ffmpeg() is None:
            self.skipTest("No hay FFmpeg para el relé de laboratorio")
        fs = 44100
        t = np.arange(fs * 12) / fs
        relay_pcm = .27 * np.sin(2 * np.pi * 307 * t)
        match = (t >= .75) & (t < 1.05)
        relay_pcm[match] = .3 * (np.sin(2*np.pi*941*t[match]) + np.sin(2*np.pi*1209*t[match]))
        buf = io.BytesIO()
        with wave.open(buf, 'wb') as wav:
            wav.setparams((1, 2, fs, 0, 'NONE', 'not compressed'))
            wav.writeframes((relay_pcm * 32767).astype('<i2').tobytes())
        data = buf.getvalue()
        class Source(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header('Content-Type', 'audio/wav')
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                try:
                    self.wfile.write(data)
                except (BrokenPipeError, ConnectionResetError):
                    pass
            def log_message(self, *args):
                pass
        with ThreadingHTTPServer(('127.0.0.1', 0), Source) as host:
            worker = Thread(target=host.serve_forever, daemon=True)
            worker.start()
            try:
                for stop_scheduled in (False, True):
                    with self.subTest(stop_scheduled=stop_scheduled):
                        self.setUp()
                        app = self.app
                        app._publicidad_clock()
                        self.tick = 0
                        app._publicidad_clock()
                        detections = Queue()
                        pcm_out = []
                        def submit(source, frames, rate):
                            self.assertEqual((source, rate), ('relay', fs))
                            pcm_out.append(float(np.max(np.abs(frames))))
                        app.audio_engine.master_bus.submit_audio = submit
                        app.audio_engine.fade_settings = {'enabled':False}
                        app._clear_event_tones = app._finish_event_recording = lambda *args: None
                        app._blocked_events.append({'name':'Unrelated blocked event'})
                        def state(value):
                            if value == 'live':
                                app.relay_live = True
                                relay.ready.set()
                            elif value == 'stopped' and app._dtmf_active:
                                app._relay_changed(value)
                        relay = app.relay = PersistentURLStreamManager(app.audio_engine.master_bus, state)
                        app.relay_live = False
                        relay.detector = DTMFDetector('*')
                        relay.tone_action = 'Reproducir publicidad'
                        relay.tone_callback = lambda: detections.put(True)
                        self.assertTrue(relay.start_stream(f'http://127.0.0.1:{host.server_port}/fixture.wav', -2))
                        try:
                            self.assertTrue(detections.get(timeout=12))
                            self.assertTrue(pcm_out and max(pcm_out) > .1)
                            proc, thread = relay.process, relay.thread
                            self.tick = 299
                            app._dtmf_break()  # queued callback on the application side
                            self.assertTrue(relay.local_break.is_set())
                            time.sleep(.13)
                            quiet_count = len(pcm_out)
                            time.sleep(.18)
                            self.assertEqual(len(pcm_out), quiet_count)
                            self.assertIs(relay.process, proc)
                            self.assertIs(relay.thread, thread)
                            if stop_scheduled:
                                app._execute_event_action({'action':'Detener retransmisión','name':'Cierre programado'})
                                self.assertTrue(relay.stop_event.is_set())
                                self.assertTrue(app._finish_publicidad_manual_relay_break())
                                time.sleep(.2)
                                self.assertFalse(app.relay_live)
                                self.assertEqual(len(pcm_out), quiet_count)
                                self.assertNotIn('Retransmisión recuperada', self.words)
                            else:
                                self.assertTrue(app._finish_publicidad_manual_relay_break())
                                until = time.monotonic() + 2
                                while len(pcm_out) <= quiet_count and time.monotonic() < until:
                                    time.sleep(.01)
                                self.assertGreater(len(pcm_out), quiet_count)
                                self.assertIs(relay.process, proc)
                                self.assertIn('Retransmisión recuperada', self.words)
                        finally:
                            relay.shutdown()
            finally:
                host.shutdown()
                worker.join(2)

    def test_prepared_stage_never_restarts_deadline(self):
        app = self.app
        self.tick = 3
        app._publicidad_clock()
        item = app._pending_scheduled_events.popleft()
        self.tick = 298
        r = AdvertisingRuntime(lambda path: self.calls.append(path), lambda token: None, lambda: self.tick)
        r.offer(item, {'sequence':[('cuña','fixture.wav')], 'close_at':None})
        self.tick = 301
        self.assertFalse(r.trigger('Reproducir publicidad', self.now(), hourly_voice=False, exclusions={},
                                   expired=app._event_wait_expired))
        self.assertFalse(r.pending)
        self.assertEqual(self.calls, [])


if __name__ == '__main__':
    unittest.main()
