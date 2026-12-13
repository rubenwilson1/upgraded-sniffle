import ast
import logging
from pathlib import Path
from types import SimpleNamespace as S
import unittest

from autointro_duck import AutoIntroDuck, autointro_music_level


class DuckTests(unittest.TestCase):
    def test_saved_volume_controls_remaining_music_not_cut_amount(self):
        for p in (0, 30, 80, 100):
            rule = {"volume": p}
            self.assertEqual(autointro_music_level(rule), p)
            self.assertEqual(rule, {"volume": p})
            with self.subTest(p=p):
                self.setUp()
                self.app._intro_duck_settings = autointro_music_level(rule) / 100
                self.audio_config.ducking_presenter_down_ms = self.audio_config.ducking_presenter_up_ms = 0
                type(self).start_intro(self.app)
                self.opts['on_started']()
                self.assertAlmostEqual(self.duck.step(0), p / 100)
                self.voice.is_playing = False
                self.assertAlmostEqual(self.duck.step(.1), 1)

    @classmethod
    def setUpClass(cls):
        src = ast.parse((Path(__file__).resolve().parents[1] / 'main_app.py').read_text(encoding='utf-8'))
        node = next(node for node in ast.walk(src) if isinstance(node, ast.FunctionDef) and node.name == '_start_intro')
        cls.audio_config = S(emision_use_dsp=False)
        ns = dict(logging=logging, audio_config=cls.audio_config)
        exec(compile(ast.Module([node], []), 'main_app.py', 'exec'), ns)
        cls.start_intro = ns['_start_intro']

    def setUp(self):
        self.audio_config.ducking_presenter_down_ms = 100
        self.audio_config.ducking_presenter_up_ms = 200
        self.duck = AutoIntroDuck()
        self.music = S(is_playing=True, _play_token=17)
        self.voice = S(is_playing=False, _play_token=9, play_track=self.play)
        self.engine = S(player_principal=self.music, player_intro=self.voice, master_bus=S(autointro_duck=self.duck))
        self.app = S(audio_engine=self.engine, relay_live=False, _intro_duck_settings=.3,
                     _intro_owner=(self.music, 17), _intro_volume=72, _intro_path='fixture.wav')

    def play(self, path, device, volume, **opts):
        self.voice.is_playing = True
        self.voice._play_token += 1
        self.opts = opts
        self.assertEqual(volume, 100)

    def test_audio_start_then_natural_end_ramps_and_leaves_voice_gain_alone(self):
        type(self).start_intro(self.app)
        self.assertEqual(self.duck.step(0), 1)
        self.opts['on_started']()
        self.assertEqual(self.duck.step(.1), 1)
        self.assertAlmostEqual(self.duck.step(.15), .65)
        self.assertAlmostEqual(self.duck.step(.2), .3)
        self.voice.is_playing = False
        self.assertAlmostEqual(self.duck.step(.3), .3)
        self.assertAlmostEqual(self.duck.step(.4), .65)
        self.assertAlmostEqual(self.duck.step(.5), 1)

    def test_presenter_adjustments_are_read_for_the_next_intro(self):
        self.audio_config.ducking_presenter_down_ms = 400
        self.audio_config.ducking_presenter_up_ms = 600
        type(self).start_intro(self.app)
        self.opts['on_started']()
        self.duck.step(0)
        self.assertAlmostEqual(self.duck.step(.2), .65)
        self.assertAlmostEqual(self.duck.step(.4), .3)
        self.voice.is_playing = False
        self.duck.step(.5)
        self.assertAlmostEqual(self.duck.step(.8), .65)
        self.assertAlmostEqual(self.duck.step(1.1), 1)

    def test_abort_or_replacement_does_not_inherit_duck(self):
        for role in ("voice", "music"):
            with self.subTest(role=role):
                self.setUp()
                replaced = getattr(self, role)
                type(self).start_intro(self.app)
                self.opts['on_started']()
                self.duck.step(0)
                self.assertAlmostEqual(self.duck.step(.1), .3)
                replaced._play_token += 1
                self.duck.step(.2)
                self.assertAlmostEqual(self.duck.step(.4), 1)
                self.assertIsNone(self.duck.request)
                self.opts['on_started']()  # queued stale callback
                self.assertIsNone(self.duck.request)

    def test_m3u_first_and_crossfade_owner_reaches_same_duck(self):
        from test_autointro_event_m3u import bind_event_route, EVENT_TRACK
        from collections import deque
        event, engine = bind_event_route()
        marks = {"started": lambda: None}
        event._event_m3u_started_marks(marks, engine.deck1, EVENT_TRACK)
        marks["started"]()
        owner, _, token = event.intro_music_started.emitted[-1]
        self.engine.player_principal = owner
        self.app._intro_owner = (owner, token)
        type(self).start_intro(self.app)
        self.opts['on_started']()
        self.duck.step(0)
        self.assertAlmostEqual(self.duck.step(.1), .3)
        event._event_m3u_remaining = deque([EVENT_TRACK])
        self.assertTrue(event._continue_event_m3u(crossfade=True))
        engine.deck2.simulate_started()
        owner, _, token = event.intro_music_started.emitted[-1]
        self.engine.player_principal = owner
        self.app._intro_owner = (owner, token)
        type(self).start_intro(self.app)
        self.opts['on_started']()
        self.assertAlmostEqual(self.duck.step(.15), .3)
        self.voice.is_playing = False
        self.duck.step(.2)
        self.assertAlmostEqual(self.duck.step(.4), 1.0)

    def test_failed_decoder_or_relay_does_not_duck(self):
        type(self).start_intro(self.app)
        self.voice.is_playing = False  # decoder failed before supplying audio
        self.assertEqual(self.duck.step(.3), 1)
        self.app.relay_live = True
        self.opts['on_started']()
        self.assertIsNone(self.duck.request)
