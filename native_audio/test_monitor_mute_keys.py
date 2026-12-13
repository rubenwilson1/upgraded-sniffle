import ast
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest

import numpy as np
from native_mixer import NativePlaybackQueue, _lib

if sys.platform != 'win32':
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import QObject, QEvent, Qt
from PySide6.QtGui import QAction, QKeyEvent, QKeySequence
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QLineEdit, QMainWindow, QWidget


class MonitorMuteTests(unittest.TestCase):
    def test_keys_toggle_two_monitors_only_from_main_not_typing(self):
        app = QApplication.instance() or QApplication([])
        tree = ast.parse(Path(__file__).resolve().parents[1].joinpath('main_app.py').read_text(encoding='utf-8'))
        cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'PhysicalOutputMuteKeys')
        words, state = [], set()
        def toggle(key):
            if key in state: state.remove(key)
            else: state.add(key)
            return key in state
        ns = dict(QObject=QObject, QEvent=QEvent, Qt=Qt, QApplication=QApplication,
                  accessibility=SimpleNamespace(speak_player=lambda text, **k: words.append(text)))
        exec(compile(ast.Module(body=[cls], type_ignores=[]), 'monitor_keys', 'exec'), ns)
        window = QMainWindow()
        editor = QLineEdit(window)
        window._is_typing_in_input = lambda: editor.hasFocus()
        window.audio_engine = SimpleNamespace(master_bus=SimpleNamespace(toggle_temporary_output_mute=toggle))
        filt = ns['PhysicalOutputMuteKeys'](window)
        app.installEventFilter(filt)
        try:
            window.show(); window.activateWindow(); app.processEvents(); window.setFocus(); app.processEvents()
            QTest.keyClick(window, Qt.Key_M, Qt.ControlModifier)
            QTest.keyClick(window, Qt.Key_M, Qt.ShiftModifier)
            self.assertEqual(state, {'monitor', 'monitor2'})
            app.sendEvent(window,QKeyEvent(QEvent.Type.KeyPress,Qt.Key_M,Qt.ControlModifier,'',True))
            self.assertEqual(len(words), 2)
            QTest.keyClick(window, Qt.Key_M)
            self.assertEqual(len(words), 2)
            QTest.keyClick(window, Qt.Key_M, Qt.ControlModifier)
            self.assertEqual(state, {'monitor2'})
            editor.setFocus(); app.processEvents(); QTest.keyClicks(editor, 'M'); self.assertEqual(editor.text(), 'M')
            QTest.keyClick(editor, Qt.Key_M, Qt.ControlModifier); self.assertEqual(len(words), 3)
            urls = []
            window._menu_add_audio_url = lambda: urls.append("URL")
            menu = window.menuBar().addMenu('&Lista')
            for key, name in [('Ctrl+Alt+U', 'Actualizar')]:
                action = QAction(name, window)
                action.setShortcut(QKeySequence(key))
                action.triggered.connect(lambda checked=False, name=name: urls.append(name))
                menu.addAction(action)
            window.setFocus(); app.processEvents()
            QTest.keyClick(window, Qt.Key_U)
            QTest.keyClick(window, Qt.Key_U, Qt.ControlModifier | Qt.AltModifier)
            self.assertEqual(urls, ['URL', 'Actualizar'])
            QTest.keyClick(window, Qt.Key_U, Qt.AltModifier)
            self.assertEqual(state, {"monitor2"})
            QTest.keyClick(window, Qt.Key_U, Qt.ControlModifier)
            QTest.keyClick(window, Qt.Key_U, Qt.ShiftModifier)
            self.assertEqual(state, {'monitor2', 'principal', 'master2'})
            self.assertFalse(menu.isVisible())
            QTest.keyClick(window, Qt.Key_U, Qt.ControlModifier)
            self.assertEqual(state, {'monitor2', 'master2'})
            editor.setFocus(); app.processEvents(); QTest.keyClicks(editor, "u")
            self.assertIn("u", editor.text()); self.assertEqual(urls, ["URL", "Actualizar"])
            dialog = QDialog(window); dialog.setModal(True); dialog.show(); app.processEvents()
            QTest.keyClick(dialog, Qt.Key_M, Qt.ShiftModifier)
            self.assertEqual(words, ['Monitor 1 silenciado', 'Monitor 2 silenciado', 'Monitor 1 activado', 'Master 1 silenciado', 'Master 2 silenciado', 'Master 1 activado'])
            dialog.close()
        finally:
            app.removeEventFilter(filt); window.close()

    @unittest.skipIf(_lib is None, 'native playback unavailable')
    def test_final_playback_gate_drains_complete_mix_and_leaves_other_outputs(self):
        monitors = [NativePlaybackQueue(3), NativePlaybackQueue(3)]
        master = NativePlaybackQueue(3)
        out = np.empty((6, 2), np.float32)
        old = np.full((6, 2), .61, np.float32)
        fresh = np.full((6, 2), .33, np.float32)
        for queue in [*monitors, master]: queue.put_nowait(old)
        monitors[0].set_muted(True)
        for queue, expected in zip([*monitors, master], [0, .61, .61]):
            self.assertEqual(queue.render(out), 6)
            np.testing.assert_allclose(out, expected)
        monitors[0].put_nowait(fresh)
        monitors[0].set_muted(False)
        monitors[0].render(out)
        np.testing.assert_array_equal(out, fresh)
