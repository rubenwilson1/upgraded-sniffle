"""Verify the two opt-in gain routes without opening a sound device."""
import ast
import os
import sys
from pathlib import Path
from types import SimpleNamespace
import unittest


if sys.platform != 'win32':
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6 import QtCore, QtGui


class KeyboardOutputVolume(unittest.TestCase):
    def setUp(self):
        source = (Path(__file__).resolve().parents[1] / 'main_app.py').read_text(encoding='utf-8')
        tree = ast.parse(source)
        window = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'RadioAutomationMainWindow')
        gain = next(n for n in window.body if isinstance(n, ast.FunctionDef) and n.name == '_adjust_keyboard_output_volume')
        self.levels = {'monitor': 72, 'principal': 94, 'monitor2': 83, 'master2': 62, 'preview': 41}
        self.speech = []
        env = dict(audio_config=SimpleNamespace(output_volumes=self.levels),
                   accessibility=SimpleNamespace(speak_player=lambda s, **_: self.speech.append(s)))
        exec(compile(ast.Module(body=[gain], type_ignores=[]), '<main_app>', 'exec'), env)
        self.change = lambda route, delta: env[gain.name](None, route, delta)

    def test_monitor_1_and_master_1_are_independent(self):
        self.assertEqual(self.change('monitor', 1), 73)
        self.assertEqual(self.change('principal', -5), 89)
        self.assertEqual(self.levels, {'monitor': 73, 'principal': 89, 'monitor2': 83, 'master2': 62, 'preview': 41})
        self.assertEqual(self.speech, ['Monitor 1, 73 por ciento', 'Master 1, 89 por ciento'])

    def test_limits_and_unrequested_targets(self):
        for route in ('monitor2', 'master2', 'preview', 'remote', 'encoder', None):
            self.assertIsNone(self.change(route, -1))
        self.assertEqual(self.change('principal', 200), 100)
        self.assertEqual(self.change('monitor', -200), 0)
        self.assertEqual(self.change('monitor', -1), 0)
        self.assertIsNone(self.change('monitor', True))
        self.assertEqual(len(self.speech), 3)
        self.assertEqual(self.speech[-1], 'Monitor 1, 0 por ciento')


class KeyboardOutputBindings(unittest.TestCase):
    def test_master_and_monitor_plus_minus_with_keypad_and_foreground_guards(self):
        source = (Path(__file__).resolve().parents[1] / 'main_app.py').read_text(encoding='utf-8')
        tree = ast.parse(source)
        node = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'PhysicalOutputVolumeKeys')
        active = SimpleNamespace(window=None, typing=False, modal=None, popup=None)
        events = []
        class FakeWindow(QtCore.QObject):
            def _is_typing_in_input(self):
                return active.typing

            def _adjust_keyboard_output_volume(self, route, amount):
                events.append((route, amount))

        parent = FakeWindow()
        active.window = parent
        env = dict(QObject=QtCore.QObject, Qt=QtCore.Qt, QEvent=QtCore.QEvent,
                   QApplication=SimpleNamespace(activeWindow=lambda: active.window, activeModalWidget=lambda: active.modal,
                                                activePopupWidget=lambda: active.popup))
        exec(compile(ast.Module(body=[node],type_ignores=[]),'<main_app>','exec'), env)
        adapter = env[node.name](parent)
        Qt = QtCore.Qt
        typ = QtCore.QEvent.Type
        def press(key, modifiers=Qt.NoModifier, kind=typ.KeyPress, repeated=False):
            event = QtGui.QKeyEvent(kind, key, modifiers, '+' if key == Qt.Key_Plus else '-', repeated)
            return adapter.eventFilter(parent, event)
        self.assertTrue(press(Qt.Key_Plus, kind=typ.ShortcutOverride))
        for mods in (Qt.NoModifier, Qt.KeypadModifier):
            self.assertTrue(press(Qt.Key_Plus, mods))
            self.assertTrue(press(Qt.Key_Minus, mods))
            self.assertTrue(press(Qt.Key_Plus, mods | Qt.ControlModifier))
            self.assertTrue(press(Qt.Key_Minus, mods | Qt.ControlModifier))
        self.assertTrue(press(Qt.Key_Plus, repeated=True))
        for mod in (Qt.AltModifier, Qt.ControlModifier | Qt.AltModifier, Qt.ShiftModifier):
            self.assertFalse(press(Qt.Key_Plus, mod))
        self.assertFalse(press(Qt.Key_M, Qt.ControlModifier))
        self.assertFalse(press(Qt.Key_U, Qt.ControlModifier))
        for attr, value in (('typing', True), ('modal', object()), ('popup', object()), ('window', None)):
            previous = getattr(active, attr)
            setattr(active, attr, value)
            try:
                self.assertFalse(press(Qt.Key_Minus))
            finally:
                setattr(active, attr, previous)
        self.assertEqual(events,[('principal',1),('principal',-1),('monitor',1),('monitor',-1)]*2)
