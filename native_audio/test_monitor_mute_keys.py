import ast
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest

import numpy as np
from native_mixer import NativePlaybackQueue, _lib, gain_clip_inplace, mix_add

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
            self.assertEqual(words, ['Monitor 1 general silenciado', 'Monitor 2 silenciado', 'Monitor 1 general activado', 'Master 1 silenciado', 'Master 2 silenciado', 'Master 1 activado'])
            dialog.close()
        finally:
            app.removeEventFilter(filt); window.close()

    @unittest.skipIf(_lib is None, 'native playback unavailable')
    def test_ctrl_m_mutes_only_local_layer_on_shared_output(self):
        import threading
        from native_cycle import NativeCycleDriver, KIND_PHYSICAL
        from remote_audio import RemoteAudioRouter
        tree = ast.parse(Path(__file__).resolve().parents[1].joinpath('main_app.py').read_text(encoding='utf-8'))
        bus = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'BroadcastMasterBus')
        names = {'toggle_temporary_output_mute', '_physical_programme_gain', '_finish_physical_mix'}
        fns = [n for n in bus.body if isinstance(n, ast.FunctionDef) and n.name in names]
        keys = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'PhysicalOutputMuteKeys')
        words = []
        namespace = dict(NativePlaybackQueue=NativePlaybackQueue, QObject=QObject, QEvent=QEvent,
                         Qt=Qt, QApplication=QApplication, audio_config=SimpleNamespace(output_volumes={'monitor': 50, 'monitor2': 100}),
                         gain_clip_inplace=gain_clip_inplace, native_mix_add=mix_add,
                         accessibility=SimpleNamespace(speak_player=lambda t, **kw: words.append(t)))
        exec(compile(ast.Module(body=[*fns, keys], type_ignores=[]), 'monitor_regression', 'exec'), namespace)
        app = QApplication.instance() or QApplication([])
        window = QMainWindow()
        window._is_typing_in_input = lambda: False
        physical = NativePlaybackQueue(3)
        remote = RemoteAudioRouter().receivers[0]
        remote.enabled = True; remote.muted = False; remote.volume = .5; remote.buffer_ms = 50
        remote.monitor_destinations = {'monitor'}
        state = SimpleNamespace(_temporary_output_mutes={'monitor': False}, _temporary_output_lock=threading.Lock(),
                                _outputs={'monitor': (8, None, physical)}, remote_monitor_slots={0})
        for name in names:
            setattr(state, name, namespace[name].__get__(state))
        window.audio_engine = SimpleNamespace(master_bus=state)
        filt = namespace['PhysicalOutputMuteKeys'](window)
        app.installEventFilter(filt)
        frames = 480
        drv = NativeCycleDriver.open(frames, 48000)
        self.addCleanup(drv.close)
        drv.add_source('local'); drv.add_dest('monitor', KIND_PHYSICAL, volume=.5, preview=True)
        drv.add_dest('monitor2', KIND_PHYSICAL, volume=1., preview=True)
        drv.receiver_config(0, remote, ['monitor'])
        try:
            window.show(); window.activateWindow(); window.setFocus(); app.processEvents()
            self.assertIs(app.activeWindow(), window)
            local = np.full((frames,2), .2, np.float32)
            received = np.full_like(local, .3)
            monitor_only = received * .5
            out = np.empty_like(local)
            for step, expected in enumerate((local*.5+monitor_only, monitor_only, local*.5+monitor_only)):
                if step:
                    QTest.keyClick(window, Qt.Key_M, Qt.ControlModifier)
                self.assertEqual(state.remote_monitor_slots, {0})
                self.assertEqual(remote.monitor_destinations, {'monitor'})
                self.assertEqual(remote.volume, .5)
                # Production fallback mixer then its normal physical queue.
                fallback = local.copy()
                state._finish_physical_mix('monitor', fallback, monitor_only, False)
                physical.put_nowait(fallback)
                self.assertEqual(physical.render(out), frames)
                np.testing.assert_allclose(out, expected, atol=2e-6)
                # Same gain used by the native cycle. No final output gate changes.
                drv.set_dest_level('monitor', state._physical_programme_gain('monitor'), False)
                for _ in range(20):
                    drv.submit('local', local); drv.receiver_receive(0, received)
                    result = drv.run(slot_order=(0,), auto_mask=0)
                np.testing.assert_allclose(result['monitor'], expected, atol=2e-6)
                np.testing.assert_allclose(result['monitor2'], local, atol=2e-6)
            self.assertEqual(words, ['Monitor 1 general silenciado', 'Monitor 1 general activado'])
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
