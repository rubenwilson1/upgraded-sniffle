"""Real Qt actions and same-profile IPC without opening any audio devices."""
import ast
import ctypes
import logging
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

if sys.platform != "win32":
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6 import QtCore, QtGui, QtTest, QtWidgets
from hide_shortcut import _MSG, request_show_existing, show_server_name, windows_alt_f4


class WindowCommandsTests(unittest.TestCase):
    def setUp(self):
        self.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        self.addCleanup(self.app.setQuitOnLastWindowClosed, True)
        profile = tempfile.TemporaryDirectory()
        self.addCleanup(profile.cleanup)
        source = Path(__file__).resolve().parents[1] / "main_app.py"
        tree = ast.parse(source.read_text(encoding="utf-8"))
        cls = next(node for node in tree.body if isinstance(node, ast.ClassDef)
                   and node.name == "RadioAutomationMainWindow")
        names = {"_setup_window_actions", "_show_at_startup", "_show_from_hide",
                 "_setup_show_server", "_serve_show_requests", "_exit_application",
                 "_setup_system_tray", "_tray_activated", "_restore_from_tray",
                 "changeEvent", "_hide_minimized_to_tray", "closeEvent"}
        cls.body = [node for node in cls.body if isinstance(node, ast.FunctionDef)
                    and node.name in names]
        env = {name: getattr(module, name) for module in (QtCore, QtGui, QtWidgets)
               for name in dir(module) if name.startswith("Q") or name == "Qt"}
        injected = next(node for node in cls.body if node.name == 'closeEvent')
        injected.body = injected.body[:2] + ast.parse('event.accept()').body
        env.update(DATA_DIR=profile.name, show_server_name=show_server_name, sys=sys,
                   windows_alt_f4=windows_alt_f4, logging=logging,
                   accessibility=SimpleNamespace(speak_player=lambda *a, **k: None))
        exec(compile(ast.fix_missing_locations(ast.Module(body=[cls], type_ignores=[])), str(source), "exec"), env)
        self.closed = []
        self.frames = []

        class Window(env["RadioAutomationMainWindow"]):
            def closeEvent(inner, event):
                self.closed.append(bool(getattr(inner, '_force_application_exit', False)))
                super().closeEvent(event)

            def _focus_principal_list(inner):
                pass

        self.window = Window()
        self.addCleanup(self.window.deleteLater)
        self.window.audio_engine = SimpleNamespace(system_settings={"tray": False, "tray_on_close": False})
        self.window._setup_system_tray()
        self.window._setup_show_server()
        self.addCleanup(self.window._show_server.close)
        self.profile = profile.name
        self.lock = QtCore.QLockFile(str(Path(self.profile) / 'instance.lock'))
        self.assertTrue(self.lock.tryLock(0))
        self.addCleanup(self.lock.unlock)
        menu = self.window.menuBar().addMenu("Lista")
        self.window._setup_window_actions(menu)
        self.minimize_action, self.exit_action = menu.actions()
        self.timer = QtCore.QTimer(self.window)
        self.timer.timeout.connect(lambda: self.frames.append(1))
        self.timer.start(5)
        self.show_active(self.window)

    def show_active(self, widget):
        widget.show()
        widget.activateWindow()
        # The test runner can lack a desktop window manager, or be in the background.
        # Select the fixture explicitly at the Qt layer after requesting native focus.
        self.app.setActiveWindow(widget)
        self.app.processEvents()
        self.assertIs(self.app.activeWindow(), widget)

    def test_minimize_restore_and_deliberate_close_are_distinct(self):
        self.minimize_action.trigger()
        self.app.processEvents()
        self.assertTrue(self.window.isVisible())
        self.assertTrue(self.window.isMinimized())
        self.assertEqual(self.closed, [])
        n = len(self.frames)
        QtTest.QTest.qWait(40)
        self.assertGreater(len(self.frames), n)
        # A second process behaves like launching the desktop shortcut. Let
        # the main event loop accept the named pipe while the client connects.
        client = QtCore.QProcess()
        client.setWorkingDirectory(str(Path(__file__).resolve().parents[1]))
        client_profile = (self.profile.swapcase().replace("\\", "/") + "/."
                          if sys.platform == "win32" else self.profile)
        client.start(sys.executable, ["-c", "import sys; from PySide6.QtCore import QCoreApplication; "
                      "from hide_shortcut import request_show_existing; from pathlib import Path; "
                      "from PySide6.QtCore import QLockFile; app = QCoreApplication([]); "
                      "lock = QLockFile(str(Path(sys.argv[1]) / 'instance.lock')); "
                      "sys.exit(2 if lock.tryLock(0) else (0 if request_show_existing(sys.argv[1]) else 1))", client_profile])
        for _ in range(200):
            if not self.window.isMinimized() and client.state() == QtCore.QProcess.NotRunning:
                break
            QtTest.QTest.qWait(20)
        self.assertEqual(client.state(), QtCore.QProcess.NotRunning)
        self.assertEqual(client.exitCode(), 0, bytes(client.readAllStandardError()))
        self.assertTrue(self.window.isVisible())
        self.assertFalse(self.window.isMinimized())
        self.assertEqual(self.closed, [])
        self.show_active(self.window)
        QtTest.QTest.keyClick(self.window, QtCore.Qt.Key_F4,
                              QtCore.Qt.ControlModifier | QtCore.Qt.AltModifier)
        self.assertEqual(self.closed, [True])
        self.assertFalse(self.window.isVisible())

    def test_missing_show_server_logs_only_error_category(self):
        unused = self.profile + "-no-server"
        with self.assertLogs("programme", level="WARNING") as logs:
            self.assertFalse(request_show_existing(unused))
        self.assertIn("conexión local no disponible", logs.output[0])
        self.assertNotIn(unused, logs.output[0])
        self.assertNotIn(show_server_name(unused), logs.output[0])

    def test_shortcuts_do_not_act_from_a_settings_dialog(self):
        dialog = QtWidgets.QDialog(self.window)
        self.addCleanup(dialog.close)
        dialog.setModal(True)
        self.show_active(dialog)
        for modifiers in (QtCore.Qt.AltModifier, QtCore.Qt.ControlModifier | QtCore.Qt.AltModifier):
            QtTest.QTest.keyClick(dialog, QtCore.Qt.Key_F4, modifiers)
            self.assertTrue(self.window.isVisible())
            self.assertEqual(self.closed, [])

    def test_shortcuts_do_not_act_from_another_top_level_window(self):
        other = QtWidgets.QWidget()
        self.addCleanup(other.close)
        self.show_active(other)
        for modifiers in (QtCore.Qt.AltModifier, QtCore.Qt.ControlModifier | QtCore.Qt.AltModifier,
                          QtCore.Qt.ControlModifier | QtCore.Qt.ShiftModifier):
            key = QtCore.Qt.Key_H if modifiers & QtCore.Qt.ShiftModifier else QtCore.Qt.Key_F4
            QtTest.QTest.keyClick(other, key, modifiers)
            self.assertTrue(self.window.isVisible())
            self.assertEqual(self.closed, [])

    def test_starts_minimized_without_recovery_channel(self):
        self.window._show_server.close()
        self.window.audio_engine.system_settings['start_minimized'] = True
        self.window._show_at_startup()
        self.app.processEvents()
        self.assertTrue(self.window.isVisible())
        self.assertTrue(self.window.isMinimized())
        self.assertEqual(self.closed, [])
        self.window.showNormal()
        self.assertFalse(self.window.isMinimized())

    @unittest.skipUnless(sys.platform == "win32", "Windows system tray platform")
    def test_tray_minimization_requires_explicit_configuration(self):
        if not QtWidgets.QSystemTrayIcon.isSystemTrayAvailable():
            self.skipTest('CI desktop does not provide a notification area')
        self.window.audio_engine.system_settings.update(tray=True, tray_on_close=True)
        self.window.close()
        QtTest.QTest.qWait(60)
        self.assertTrue(self.window._tray_icon.isVisible())
        self.assertFalse(self.window.isVisible())
        restore = self.window._tray_icon.contextMenu().actions()[0]
        restore.trigger()
        self.app.processEvents()
        self.assertTrue(self.window.isVisible())
        self.assertFalse(self.window.isMinimized())

    def test_windows_classifies_only_exact_alt_f4_and_swallows_repeat(self):
        msg = _MSG()
        msg.message = 0x0104
        msg.wParam = 0x73
        msg.lParam = 1 << 29
        with patch.object(ctypes, "windll", SimpleNamespace(user32=SimpleNamespace(
                GetKeyState=lambda key: 0)), create=True):
            self.assertEqual(windows_alt_f4(ctypes.addressof(msg)), (True, False))
            msg.lParam |= 1 << 30
            self.assertEqual(windows_alt_f4(ctypes.addressof(msg)), (True, True))
            msg.lParam = 0
            self.assertEqual(windows_alt_f4(ctypes.addressof(msg)), (False, False))
        msg.lParam = 1 << 29
        for modifier in (0x10, 0x11, 0x5B, 0x5C):
            with patch.object(ctypes, "windll", SimpleNamespace(user32=SimpleNamespace(
                    GetKeyState=lambda key: 0x8000 if key == modifier else 0)), create=True):
                self.assertEqual(windows_alt_f4(ctypes.addressof(msg)), (False, False))

    @unittest.skipUnless(sys.platform == "win32", "Windows native dispatch")
    def test_windows_native_minimize_and_restore_preserve_same_hwnd(self):
        from ctypes import wintypes
        user = ctypes.windll.user32
        user.SendMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
        user.IsIconic.argtypes = (wintypes.HWND,)
        user.IsWindowVisible.argtypes = (wintypes.HWND,)
        user.GetWindowLongW.argtypes = (wintypes.HWND, ctypes.c_int)
        hwnd = int(self.window.winId())
        self.assertTrue(user.GetWindowLongW(hwnd, -16) & 0x00020000, 'WS_MINIMIZEBOX')
        user.SendMessageW(hwnd, 0x0112, 0xF020, 0)  # WM_SYSCOMMAND / SC_MINIMIZE
        QtTest.QTest.qWait(100)
        self.assertTrue(user.IsIconic(hwnd))
        self.assertTrue(user.IsWindowVisible(hwnd))
        self.assertEqual(self.closed, [])
        user.SendMessageW(hwnd, 0x0112, 0xF120, 0)  # SC_RESTORE, same route as Windows taskbar
        QtTest.QTest.qWait(120)
        self.assertFalse(user.IsIconic(hwnd))
        self.assertTrue(user.IsWindowVisible(hwnd))
        self.assertFalse(self.window.isMinimized())
        self.assertEqual(int(self.window.winId()), hwnd)
        self.assertEqual(self.closed, [])
        user.SendMessageW(hwnd, 0x0112, 0xF060, 0)  # SC_CLOSE, native system close
        QtTest.QTest.qWait(100)
        self.assertEqual(self.closed, [False])
        self.assertFalse(user.IsWindowVisible(hwnd))
