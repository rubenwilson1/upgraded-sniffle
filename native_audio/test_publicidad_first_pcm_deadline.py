"""The exact close timer is tied to one block and does not count opening time."""
import ast
import logging
import math
from pathlib import Path
from types import SimpleNamespace as NS
import unittest

from publicidad_runtime import AdvertisingRuntime


class FirstPCMDeadlineTests(unittest.TestCase):
    def setUp(self):
        tree = ast.parse((Path(__file__).resolve().parents[1] / 'main_app.py').read_text(encoding='utf-8'))
        node = next(fn for fn in ast.walk(tree) if isinstance(fn, ast.FunctionDef) and fn.name == '_publicidad_started')
        self.timers = []
        ns = dict(logging=logging, QTimer=NS(singleShot=lambda ms, fn: self.timers.append((ms, fn))), math=math)
        exec(compile(ast.Module(body=[node], type_ignores=[]), 'main_app.py', 'exec'), ns)
        self.started = ns[node.name]
        self.now = 123.4
        self.closes = []
        self.runtime = AdvertisingRuntime(lambda _: 3, lambda _: None, lambda:self.now)
        self.state = {'actual_start':None,'close_at':'00:01'}
        self.runtime.state = self.state
        self.runtime.current = (3, 'cuña')
        self.runtime.block = {'name': 'Cuña de prueba'}
        self.deck = NS(deck_num=1)
        self.app = NS(_publicidad_runtime=self.runtime, _publicidad_playing_deck=self.deck,
                      audio_engine=NS(presenter_settings={'rules':[]}),
                      _publicidad_tick=lambda: self.closes.append(self.now))

    def test_first_audio_arms_once_and_corrects_an_early_qt_tick(self):
        self.started(self.app, self.deck, 3, 123.0)
        self.started(self.app, self.deck, 3, 123.5)
        self.assertTrue(self.state['spot_aired'])
        self.assertEqual(len(self.timers),1)
        ms, fire = self.timers.pop()
        self.assertTrue(599 <= ms <= 601, ms)
        self.now=123.999
        fire()
        self.assertFalse(self.closes)
        _, fire = self.timers.pop()
        self.now=124.0
        fire()
        self.assertEqual(self.closes,[124.0])

    def test_stale_audio_and_replacement_block_do_not_run_timer(self):
        self.started(self.app, self.deck, 2, 123.0)
        self.assertFalse(self.timers)
        self.started(self.app, self.deck, 3, 123.0)
        self.runtime.state = {'actual_start':None,'close_at':'00:02'}
        self.now=124.2
        self.timers.pop()[1]()
        self.assertFalse(self.closes)
