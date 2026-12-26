import ast
import collections
import logging
import math
import threading
from pathlib import Path
from types import SimpleNamespace as S
import unittest
from unittest.mock import patch


def dispatch_fn(clock, schedule):
    root = ast.parse(Path('main_app.py').read_text(encoding='utf-8'))
    names = {'_execute_immediate_event', '_protected_hourly_in_progress'}
    nodes = [n for n in ast.walk(root) if isinstance(n, ast.FunctionDef) and n.name in names]
    ns = dict(logging=logging, math=math, deque=collections.deque, time=S(monotonic=lambda: clock[0]),
              QTimer=S(singleShot=schedule), accessibility=S(speak_player=lambda *_a, **_kw: None),
              play_instead_of_insert=lambda e: e, _REMOTE_RECEPTION_ACTIONS=set())
    exec(compile(ast.Module(body=nodes, type_ignores=[]), 'main_app.py', 'exec'), ns)
    return ns['_execute_immediate_event'], ns['_protected_hourly_in_progress']


class ImmediateMusicHandoff(unittest.TestCase):
    def run_case(self, lane, seconds=.12, *, handoff_delay=.13, tail=6720,
                 manual=False, protected=False, overlay=False, blocked=False, configured=5.0, cart_also=False):
        clock = [0.]
        timers, events, stops, fade_calls, clear = collections.deque(), [], [], [], []
        def schedule(ms, cb):
            timers.append((clock[0]+ms/1000, cb))
        def make_deck(name):
            d = S(source_id=name, is_playing=(name == lane or cart_also and name == "sint"),
                  volume_pct=100, _play_token=11)
            def stop():
                if d.is_playing:
                    stops.append((clock[0], name, d.volume_pct))
                d.is_playing = False
            d.stop = stop
            d.begin_handoff_fade = lambda token, sec: fade_calls.append((name, token, sec))
            d.handoff_fade_finished = lambda token: clock[0] >= handoff_delay
            return d
        main, back, sint, intro, hour, toks = [make_deck(k) for k in ('main','back','sint','intro','hour','toks')]
        engine = S(principal_decks=[main,back], player_sintonias=sint, player_intro=intro,
                   player_hora=hour, player_toks=toks,
                   fade_settings={'enabled': True, 'out': seconds, 'overlap': seconds, 'curve': 'power'},
                   immediate_music_handoff_seconds=configured,
                   master_bus=S(block_size=480, sample_rate=48000,
                                source_buffer_frames=lambda _:tail, clear_source=clear.append),
                   stop_principal=lambda: (main.stop(),back.stop(),intro.stop()))
        obj = S(audio_engine=engine, _pending_scheduled_events=collections.deque(), _blocked_events=[],
                _event_lock=blocked, relay_live=False, relay=S(thread=None),
                _event_wait_expired=lambda e: False, _hidden_event_active=lambda: protected,
                _intro_timer=S(stop=lambda:None), _silence_timer=S(stop=lambda:None),
                _stop_overlay_decks_for_immediate=lambda: None,
                _execute_scheduled_event=lambda e: events.append((clock[0],e)))
        fn, hourly_protection = dispatch_fn(clock, schedule)
        obj._protected_hourly_in_progress = hourly_protection.__get__(obj)
        obj._execute_immediate_event = lambda e: fn(obj, e)
        obj._execute_immediate_event({'action':'Reproducir Archivo de Audio...', 'param':'event.wav',
            'immediate': True, 'kind':'Superpuesto' if overlay else 'Normal', '_manual_dispatch':manual})
        self.assertEqual(engine.fade_settings['out'], seconds)
        while timers:
            clock[0], cb = timers.popleft()
            cb()
        return obj, events, stops, fade_calls, clear

    def test_music_drains_before_scheduled_event_on_either_deck(self):
        for lane in ('main','back'):
            with self.subTest(lane=lane):
                obj, events, stops, fades, clear = self.run_case(lane)
                self.assertEqual(fades, [(lane, 11, .12)])
                self.assertEqual(len(stops), 1)
                self.assertEqual(len(events), 1)
                self.assertGreaterEqual(events[0][0], .28)
                self.assertLess(events[0][0], .30)
                self.assertEqual(events[0][0], stops[0][0])
                self.assertTrue(events[0][1]['_immediate_faded'])
                self.assertFalse(obj._immediate_fade_active)
                self.assertNotIn('sint', clear)

    def test_always_uses_effective_output_not_legacy_independent_setting(self):
        for legacy in (None, .05, 5.):
            with self.subTest(legacy=legacy):
                _, events, _, fades, _ = self.run_case('main', .35, configured=legacy, handoff_delay=.37)
                self.assertEqual(fades, [('main', 11, .35)])
                self.assertGreaterEqual(events[0][0], .52)
                self.assertLess(events[0][0], .54)
        self.assertEqual(self.run_case('main', 0, configured=5.)[1][0][0], 0)
        self.assertEqual(self.run_case('main', 0, configured=5.)[3], [])
        self.assertNotIn('sint', self.run_case('sint', 0, configured=5.)[4])

    def test_independent_cart_is_not_stopped_and_does_not_delay_events(self):
        obj, events, stops, fades, clear = self.run_case('sint')
        self.assertEqual(events[0][0], 0)
        self.assertEqual((stops, fades, clear), ([], [], []))
        self.assertTrue(obj.audio_engine.player_sintonias.is_playing)
        obj, events, stops, fades, clear = self.run_case('main', cart_also=True)
        self.assertEqual(fades, [('main', 11, .12)])
        self.assertTrue(.28 <= events[0][0] < .30)
        self.assertEqual([name for _, name, _ in stops], ['main'])
        self.assertNotIn('sint', clear)
        self.assertTrue(obj.audio_engine.player_sintonias.is_playing)

    def test_does_not_change_manual_protected_blocked_or_overlay(self):
        for opts in ({'manual':True}, {'protected':True}):
            _, events, _, fades, _ = self.run_case('main', 5., **opts)
            self.assertGreaterEqual(events[0][0], 5)
            self.assertEqual(fades, [])
        obj, events, _, fades, _ = self.run_case('main', blocked=True)
        self.assertEqual((events,fades), ([],[]))
        self.assertEqual(len(obj._blocked_events), 1)
        self.assertEqual(self.run_case('main', overlay=True)[1][0][0], 0)

    def test_stalled_deck_cannot_prevent_dispatch_indefinitely(self):
        _, events, _, _, _ = self.run_case('main', handoff_delay=10, tail=48000)
        self.assertLessEqual(events[0][0], 1.14)


class RenderedMusicHandoff(unittest.TestCase):
    def test_sample_ramp_reaches_zero_and_next_token_starts_at_full_gain(self):
        import tempfile
        import threading
        import time
        import numpy as np
        import soundfile as sf
        from player import AudioPlayerDeck

        rate = 48_000
        captured = []
        lock = threading.Lock()
        received = threading.Event()
        def submit(_key, audio, sr, **_kwargs):
            self.assertEqual(sr, rate)
            with lock:
                captured.append(audio[:, 0].copy())
                received.set()
        engine = S(master_bus=S(sample_rate=rate, submit_audio=submit, clear_source=lambda _: None),
                   is_ducking_needed=lambda: False)
        deck = AudioPlayerDeck('fixture')
        self.addCleanup(deck.stop)
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / 'steady.wav')
            sf.write(path, np.full((rate*2, 2), .25, dtype=np.float32), rate, subtype='FLOAT')
            deck.play_track(path, -2, 100, engine=engine)
            self.assertTrue(received.wait(2))
            token = deck._play_token
            self.assertTrue(deck.begin_handoff_fade(token, .12))
            deadline = time.monotonic() + 2
            while not deck.handoff_fade_finished(token) and time.monotonic() < deadline:
                time.sleep(.005)
            self.assertTrue(deck.handoff_fade_finished(token))
            with lock:
                waveform = np.concatenate(captured)
            start = np.flatnonzero(waveform < .25)[0] - 1
            np.testing.assert_allclose(waveform[start:start+5761], .25*np.maximum(0, 1-np.arange(5761)/5760), atol=1e-7)
            self.assertEqual(float(waveform[-1]), 0.)
            deck.stop()
            self.assertFalse(deck.begin_handoff_fade(token, .12))
            with lock:
                captured.clear()
                received.clear()
            deck.play_track(path, -2, 100, engine=engine)
            self.assertTrue(received.wait(2))
            with lock:
                self.assertEqual(float(captured[0][0]), .25)
            deck.stop()

class PreparedImmediateMusicHandoff(unittest.TestCase):
    def setup_case(self):
        root = ast.parse(Path('main_app.py').read_text(encoding='utf-8'))
        fn_name = '_try_prepared_immediate_music_handoff'
        fn = next(n for n in ast.walk(root) if isinstance(n, ast.FunctionDef) and n.name == fn_name)
        stops, schedules, launches, fades, takes = [], [], [], [], []
        ns = dict(math=math, threading=threading, time=S(monotonic=lambda:100.),
                  QTimer=S(singleShot=lambda *args: schedules.append(args)))
        cross = next(n for n in ast.walk(root) if isinstance(n, ast.FunctionDef) and n.name == '_arm_immediate_music_cross')
        exec(compile(ast.Module(body=[fn, cross], type_ignores=[]), 'main_app.py', 'exec'), ns)
        def begin(token,seconds,anchor):
            fades.append((token,seconds))
            anchor(100.,.15)
            return True
        old = S(current_track='out.wav', _play_token=8, source_id='old', is_playing=True, first_submit_at=99.0,
                duration_seconds=4.0, stop=lambda:stops.append('stop'),
                begin_handoff_fade=begin, handoff_fade_finished=lambda _:True)
        bus = S(sample_rate=48000, block_size=480, source_buffer_frames=lambda _:7200,
                clear_source=lambda source:stops.append(source))
        prep = S(take=lambda path:(takes.append(path), 'decoded')[1])
        obj = S(audio_engine=S(player_principal=old, principal_decks=[old, S(is_playing=False)], master_bus=bus), _scheduled_audio_prep=prep,
                _protected_hourly_in_progress=lambda:False, _automatic_remote_busy=lambda:False,
                _hourly_due_soon=lambda _:False, relay_live=False,
                _ordinary_overlap_track=lambda path:path in ('out.wav','next.wav'))
        obj._arm_immediate_music_cross = ns['_arm_immediate_music_cross'].__get__(obj)
        obj._execute_scheduled_event = lambda ev: launches.append((ev,obj._crossfading))
        ev = dict(action='Reproducir Archivo de Audio...',kind='Normal',param='next.wav',immediate=True)
        return ns[fn_name], obj, ev, old, stops, schedules, launches, fades, takes

    def test_early_submit_uses_one_free_deck_and_preserves_old_deadline(self):
        fn,obj,ev,old,stops,schedules,launches,fades,takes = self.setup_case()
        self.assertTrue(fn(obj,ev,.05,[(old,8,100)]))
        self.assertEqual(takes,['next.wav'])
        self.assertEqual(fades,[(8,.05)])
        self.assertEqual(stops,[])
        entry, crossfading = launches[0]
        self.assertTrue(crossfading)
        self.assertTrue(entry['_immediate_faded'])
        self.assertAlmostEqual(entry['_earliest_event_pcm_at'](),100.14)
        self.assertEqual(entry['_decoded_immediate'],('next.wav','decoded'))
        self.assertFalse(obj._crossfading)
        self.assertEqual(schedules[0][0],50)
        old._play_token += 1
        schedules[0][1]()
        self.assertEqual(stops,[])

    def test_m3u_uses_prepared_music_path_but_not_bulletin_or_locked_playlist(self):
        fn,obj,ev,old,stops,schedules,launches,fades,takes = self.setup_case()
        ev.update(param='next.m3u', _prepared_m3u_first='next.wav')
        for change in ({'_informativo_due': True}, {'_publicidad': True}, {'block': True}, {'_prepared_m3u_first': 'spoken.mp3'}):
            self.assertFalse(fn(obj,dict(ev,**change),.05,[(old,8,100)]))
        self.assertFalse(takes)
        self.assertTrue(fn(obj,ev,.05,[(old,8,100)]))
        self.assertEqual(takes,['next.wav'])
        self.assertEqual(launches[0][0]['param'],'next.m3u')
        self.assertTrue(launches[0][0]['_prepared_music_handoff'])

    def test_protection_does_not_consume_cache_or_fade(self):
        fn,obj,ev,old,stops,schedules,launches,fades,takes = self.setup_case()
        obj._protected_hourly_in_progress = lambda: True
        self.assertFalse(fn(obj,ev,.05,[(old,8,100)]))
        self.assertFalse(fn(obj,dict(ev,record_event=True),.05,[(old,8,100)]))
        self.assertEqual((takes,fades,launches,schedules),([],[],[],[]))

    def test_old_recording_setting_no_longer_changes_handoff(self):
        fn,obj,ev,old,stops,schedules,launches,fades,takes = self.setup_case()
        self.assertTrue(fn(obj,dict(ev,record_event=True),.05,[(old,8,100)]))
        self.assertEqual(takes,['next.wav'])
        self.assertEqual(fades,[(8,.05)])
        self.assertEqual(len(launches),1)
        self.assertTrue(launches[0][0]['_prepared_music_handoff'])

    def test_cold_file_keeps_current_audio_until_prepared(self):
        fn,obj,ev,old,stops,schedules,launches,fades,takes = self.setup_case()
        obj._scheduled_audio_prep = None
        result = S(offer=lambda *a,**kw:True, take=lambda _: 'decoded')
        before = []
        obj._execute_immediate_event = lambda event: (before.append(event), fn(obj,event,.4,[(old,8,100)]))
        with patch('scheduled_audio_prep.ScheduledAudioPrep',return_value=result), patch('scheduled_audio_prep.safe_local_audio',return_value=True):
            self.assertTrue(fn(obj,ev,.4,[(old,8,100)]))
            self.assertTrue(obj._immediate_fade_active)
            self.assertEqual((fades,stops,launches),([],[],[]))
            schedules.pop(0)[1]()
        self.assertEqual(fades,[(8,.4)])
        self.assertEqual(stops,[])
        self.assertEqual(len(launches),1)
        self.assertEqual(before[0]['_music_handoff_decoded'],'decoded')
        self.assertFalse(obj._immediate_fade_active)

    def test_switching_programme_while_preparing_does_not_take_it_back(self):
        fn,obj,ev,old,stops,schedules,launches,fades,takes = self.setup_case()
        obj._scheduled_audio_prep = None
        with patch('scheduled_audio_prep.ScheduledAudioPrep',return_value=S(offer=lambda *a,**kw:True,take=lambda _:None)), patch('scheduled_audio_prep.safe_local_audio',return_value=True):
            self.assertTrue(fn(obj,ev,.4,[(old,8,100)]))
            old._play_token += 1
            schedules.pop(0)[1]()
        self.assertEqual((fades,stops,launches),([],[],[]))
        self.assertFalse(obj._immediate_fade_active)

    def test_inherited_shorter_overlap_does_not_shorten_outgoing_fade(self):
        fn,obj,ev,old,stops,schedules,launches,fades,takes = self.setup_case()
        self.assertTrue(fn(obj,ev,.4,[(old,8,100)],blend=.2))
        self.assertEqual(fades,[(8,.4)])
        self.assertAlmostEqual(launches[0][0]['_earliest_event_pcm_at'](),100.34)
