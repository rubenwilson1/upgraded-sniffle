"""Real Qt actions and same-profile IPC without opening any audio devices."""
import ast
import ctypes
import logging
import os
from pathlib import Path
import sys
import subprocess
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
        names = {"_setup_window_actions", "_show_at_startup", "_startup_to_tray", "_ensure_windows_start_minimized", "_show_from_hide",
                 "_reassert_startup_minimized",
                 "_setup_show_server", "_serve_show_requests", "_exit_application", "_focus_principal_list",
                 "_minimize_main_window", "_system_tray_available", "_show_minimized_tray_icon",
                 "_on_minimized_tray_activated", "nativeEvent", "closeEvent"}
        cls.body = [node for node in cls.body if isinstance(node, ast.FunctionDef)
                    and node.name in names]
        env = {name: getattr(module, name) for module in (QtCore, QtGui, QtWidgets)
               for name in dir(module) if name.startswith("Q") or name == "Qt"}
        injected = next(node for node in cls.body if node.name == 'closeEvent')
        injected.body = ast.parse('event.accept()').body
        env.update(DATA_DIR=profile.name, show_server_name=show_server_name, sys=sys,
                   windows_alt_f4=windows_alt_f4, logging=logging,
                   accessibility=SimpleNamespace(speak_player=lambda *a, **k: None))
        exec(compile(ast.fix_missing_locations(ast.Module(body=[cls], type_ignores=[])), str(source), "exec"), env)
        self.closed = []
        self.frames = []
        self.focus_requests = []

        class Window(env["RadioAutomationMainWindow"]):
            def closeEvent(inner, event):
                self.closed.append(True)
                super().closeEvent(event)

            def _focus_principal_list(inner):
                self.focus_requests.append(inner.isVisible())
                super()._focus_principal_list()

        self.window = Window()
        self.window.setWindowTitle("Servicios de Radio Broadcaster - Perfil: Prueba")
        self.window.deck_principal_list = QtWidgets.QListWidget(self.window)
        self.window.deck_principal_list.setAccessibleName("Principal")
        self.window.deck_principal_list.addItem("Pista de prueba")
        self.window.setCentralWidget(self.window.deck_principal_list)
        # Force branch coverage; this does not assert how the host shell exposes its tray.
        self.window._system_tray_available = lambda: True
        self.addCleanup(self.window.deleteLater)
        self.window.audio_engine = SimpleNamespace(system_settings={"tray": False, "tray_on_close": False})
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
        QtTest.QTest.keyClick(self.window, QtCore.Qt.Key_F4, QtCore.Qt.AltModifier)
        self.app.processEvents()
        self.assertFalse(self.window.isVisible())
        self.assertFalse(self.window.isMinimized())
        self.assertTrue(self.window._minimized_tray_icon.isVisible())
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
            if self.window.isVisible() and client.state() == QtCore.QProcess.NotRunning:
                break
            QtTest.QTest.qWait(20)
        self.assertEqual(client.state(), QtCore.QProcess.NotRunning)
        self.assertEqual(client.exitCode(), 0, bytes(client.readAllStandardError()))
        self.assertTrue(self.window.isVisible())
        self.assertFalse(self.window.isMinimized())
        self.assertFalse(self.window._minimized_tray_icon.isVisible())
        self.assertEqual(self.closed, [])
        self.show_active(self.window)
        QtTest.QTest.keyClick(self.window, QtCore.Qt.Key_F4,
                              QtCore.Qt.ControlModifier | QtCore.Qt.AltModifier)
        self.assertEqual(self.closed, [True])
        self.assertFalse(self.window.isVisible())

    def test_tray_has_named_restore_action_and_activation_uses_same_window(self):
        self.window.showMaximized()
        self.app.setActiveWindow(self.window)
        self.app.processEvents()
        self.window._minimize_main_window()
        icon = self.window._minimized_tray_icon
        action = icon.contextMenu().defaultAction()
        self.assertEqual(icon.toolTip(), self.window.windowTitle())
        self.assertFalse(icon.icon().isNull())
        self.assertEqual(action.text(), "Abrir ventana de Broadcaster")
        self.assertFalse(self.window.isVisible())
        menu = icon.contextMenu()
        menu.popup(QtCore.QPoint(20, 20))
        menu.setActiveAction(action)
        QtTest.QTest.keyClick(menu, QtCore.Qt.Key_Return)
        QtTest.QTest.qWait(160)
        self.assertTrue(self.window.isVisible())
        self.assertTrue(self.window.isMaximized())
        self.assertFalse(icon.isVisible())
        self.assertIn(True, self.focus_requests)
        self.assertIs(self.window.focusWidget(), self.window.deck_principal_list)
        self.app.setActiveWindow(self.window)
        self.window._minimize_main_window()
        self.assertIs(icon, self.window._minimized_tray_icon)
        icon.activated.emit(QtWidgets.QSystemTrayIcon.ActivationReason.Trigger)
        self.assertTrue(self.window.isVisible())
        self.assertFalse(icon.isVisible())
        self.assertEqual(self.closed, [])

    def test_no_tray_uses_taskbar_not_unrecoverable_hide(self):
        self.window._system_tray_available = lambda: False
        self.window._minimize_main_window()
        self.app.processEvents()
        self.assertTrue(self.window.isVisible())
        self.assertTrue(self.window.isMinimized())
        self.assertIsNone(getattr(self.window, "_minimized_tray_icon", None))
        self.assertEqual(self.closed, [])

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
        self.window._system_tray_available = lambda: False  # taskbar fallback
        self.window._show_server.close()
        self.window.audio_engine.system_settings['start_minimized'] = True
        self.window._show_at_startup()
        self.app.processEvents()
        self.assertTrue(self.window.isVisible())
        self.assertTrue(self.window.isMinimized())
        self.assertEqual(self.closed, [])
        self.window.showNormal()
        self.assertFalse(self.window.isMinimized())

    @unittest.skipUnless(sys.platform == 'win32', 'Windows notification area')
    def test_starts_directly_in_the_tray_without_a_window_among_the_others(self):
        self.window._system_tray_available = lambda: True
        self.window.audio_engine.system_settings['start_minimized'] = True
        self.window._show_at_startup()
        self.app.processEvents()
        self.assertFalse(self.window.isVisible())
        self.assertTrue(self.window._minimized_tray_icon.isVisible())
        self.assertEqual(self.closed, [])
        # Rubén la abre desde la bandeja: se muestra y ya no se reafirma.
        self.window._show_from_hide()
        self.assertTrue(self.window.isVisible())
        self.window._reassert_startup_minimized()
        self.assertTrue(self.window.isVisible())

    @unittest.skipUnless(sys.platform == 'win32', 'Windows notification area')
    def test_taskbar_fallback_moves_to_the_tray_when_it_becomes_available(self):
        self.window._system_tray_available = lambda: False
        self.window.audio_engine.system_settings['start_minimized'] = True
        self.window._show_at_startup()
        self.app.processEvents()
        self.assertTrue(self.window.isMinimized())
        self.window._system_tray_available = lambda: True
        self.window._reassert_startup_minimized()
        self.app.processEvents()
        self.assertFalse(self.window.isVisible())

    def test_startup_minimized_is_reasserted_until_user_opens_it(self):
        # La shell de Windows puede normalizar la ventana al iniciar sesión:
        # la reafirmación la minimiza de nuevo, pero respeta que él la abra.
        self.window._system_tray_available = lambda: False  # taskbar fallback
        self.window.audio_engine.system_settings['start_minimized'] = True
        self.window._show_at_startup()
        self.app.processEvents()
        self.assertTrue(self.window.isMinimized())
        # La shell la normaliza sin acción suya: la reafirmación la minimiza.
        self.window.showNormal()
        self.assertFalse(self.window.isMinimized())
        self.window._reassert_startup_minimized()
        self.app.processEvents()
        self.assertTrue(self.window.isMinimized())
        # Él la abre a propósito: la reafirmación queda desactivada.
        self.window.showNormal()
        self.window._show_from_hide()
        self.assertFalse(self.window.isMinimized())
        self.window.showMinimized()
        self.window.showNormal()
        self.window._reassert_startup_minimized()
        self.app.processEvents()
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

    @unittest.skipUnless(sys.platform == "win32", "Windows Explorer required")
    def test_windows_tray_available_branch_with_explorer_present(self):
        from ctypes import wintypes
        user = ctypes.windll.user32
        user.FindWindowW.argtypes = (wintypes.LPCWSTR, wintypes.LPCWSTR)
        user.FindWindowW.restype = wintypes.HWND
        if not user.FindWindowW("Shell_TrayWnd", None):
            self.skipTest("Explorer notification area not available on this desktop")
        del self.window._system_tray_available  # native tray detection for this test
        self.assertTrue(self.window._system_tray_available())
        self.window._minimize_main_window()
        self.assertFalse(self.window.isVisible())
        tray = self.window._minimized_tray_icon
        self.assertTrue(tray.isVisible())
        tray.contextMenu().defaultAction().trigger()
        self.assertTrue(self.window.isVisible())
        self.assertFalse(tray.isVisible())

    @unittest.skipUnless(sys.platform == "win32", "Windows native dispatch")
    def test_windows_native_tray_and_restore_preserve_same_hwnd(self):
        from ctypes import wintypes
        user = ctypes.windll.user32
        user.SendMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
        user.IsIconic.argtypes = (wintypes.HWND,)
        user.IsWindowVisible.argtypes = (wintypes.HWND,)
        user.GetWindowLongW.argtypes = (wintypes.HWND, ctypes.c_int)
        hwnd = int(self.window.winId())
        self.assertTrue(user.GetWindowLongW(hwnd, -16) & 0x00020000, 'WS_MINIMIZEBOX')
        user.SendMessageW(hwnd, 0x0104, 0x73, (1 << 29) | 1)  # native Alt+F4
        QtTest.QTest.qWait(100)
        self.assertFalse(user.IsWindowVisible(hwnd))
        self.assertTrue(self.window._minimized_tray_icon.isVisible())
        self.assertEqual(self.closed, [])
        self.window._minimized_tray_icon.contextMenu().defaultAction().trigger()
        QtTest.QTest.qWait(120)
        self.assertFalse(user.IsIconic(hwnd))
        self.assertTrue(user.IsWindowVisible(hwnd))
        self.assertFalse(self.window.isMinimized())
        self.assertEqual(int(self.window.winId()), hwnd)
        self.assertEqual(self.closed, [])
        user.SendMessageW(hwnd, 0x0112, 0xF060, 0)  # SC_CLOSE, native system close
        QtTest.QTest.qWait(100)
        self.assertEqual(self.closed, [True])
        self.assertFalse(user.IsWindowVisible(hwnd))


class _IsolatedWindowCommand(unittest.TestCase):
    def __init__(self, name):
        super().__init__('run_isolated')
        self.name = name

    def shortDescription(self):
        return self.name

    def run_isolated(self):
        root = Path(__file__).resolve().parents[1]
        target = 'native_audio.test_window_visibility_commands.WindowCommandsTests.' + self.name
        run = subprocess.run([sys.executable, '-X', 'faulthandler', '-m', 'unittest', target, '-v'],
                             cwd=root, capture_output=True, text=True, encoding='utf-8',
                             errors='replace', env=dict(os.environ, PYTHONUTF8='1'), timeout=25)
        print(run.stdout + run.stderr, flush=True)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn('Ran 1 test', run.stderr)


def load_tests(loader, tests, pattern):
    # These HWND and tray assertions need the real Windows Qt plugin, but not
    # the QApplication/event queue kept alive for other tests in discovery.
    if sys.platform != 'win32':
        return loader.loadTestsFromTestCase(WindowCommandsTests)
    return unittest.TestSuite(_IsolatedWindowCommand(name)
                              for name in loader.getTestCaseNames(WindowCommandsTests))
