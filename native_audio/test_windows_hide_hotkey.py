"""Windows registration and real Qt message dispatcher, without injecting keys."""
import ctypes
import sys
import unittest


@unittest.skipUnless(sys.platform == "win32", "Win32 hotkey integration")
class WindowsHideHotkeyTests(unittest.TestCase):
    def test_registered_fixed_hotkey_reaches_qt_dispatcher(self):
        from ctypes import wintypes
        from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer
        from hide_shortcut import FIXED_HIDE_SHORTCUT, GlobalHotkey, WM_HOTKEY

        app = QCoreApplication.instance() or QCoreApplication([])
        api = ctypes.WinDLL("user32", use_last_error=True)
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.GetCurrentThreadId.restype = wintypes.DWORD
        api.PostThreadMessageW.argtypes = (
            wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
        api.PostThreadMessageW.restype = wintypes.BOOL
        hotkey = GlobalHotkey()
        loop = QEventLoop()
        received = []

        def mark():
            received.append(True)
            loop.quit()

        hotkey.triggered.connect(mark)
        app.installNativeEventFilter(hotkey.event_filter)
        try:
            self.assertTrue(hotkey.configure(0, FIXED_HIDE_SHORTCUT),
                            "RegisterHotKey failed for Ctrl+Shift+H")
            self.assertTrue(api.PostThreadMessageW(
                kernel.GetCurrentThreadId(), WM_HOTKEY, hotkey._hotkey_id,
                (ord("H") << 16) | 6), ctypes.get_last_error())
            QTimer.singleShot(1500, loop.quit)
            loop.exec()
            self.assertEqual(received, [True], "Qt did not dispatch WM_HOTKEY")
        finally:
            hotkey.shutdown()
            app.removeNativeEventFilter(hotkey.event_filter)
