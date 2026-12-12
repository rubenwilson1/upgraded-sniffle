"""Atajo global de Windows para ocultar o mostrar el programa (Rubén, dic 2026).

RegisterHotKey funciona con el foco en cualquier aplicación, a diferencia de
los QShortcut del programa, que solo responden cuando una ventana propia está
activa. Todo es inofensivo fuera de Windows: parsea pero no registra nada.
"""
import ctypes
import hashlib
import logging
import ntpath
import sys
from ctypes import wintypes

try:
    from PySide6.QtCore import QObject, Signal
    from PySide6.QtGui import QWindow
    _QT = True
except ImportError:  # sin Qt (pruebas de las funciones puras)
    QWindow = QObject = None
    Signal = None
    _QT = False

WM_HOTKEY = 0x0312
MOD_NOREPEAT = 0x4000
FIXED_HIDE_SHORTCUT = "Ctrl+Shift+H"
_MODS = {
    "ctrl": 0x0002,
    "control": 0x0002,
    "alt": 0x0001,
    "shift": 0x0004,
    "meta": 0x0008,
    "win": 0x0008,
}
# Teclas habituales además de letras, dígitos y F1-F24.
_KEYS = {
    "space": 0x20, "backspace": 0x08, "tab": 0x09, "return": 0x0D, "enter": 0x0D,
    "esc": 0x1B, "escape": 0x1B,
    "delete": 0x2E, "del": 0x2E, "supr": 0x2E,
    "insert": 0x2D, "ins": 0x2D,
    "home": 0x24, "inicio": 0x24, "end": 0x23, "fin": 0x23,
    "pageup": 0x21, "prior": 0x21, "avpag": 0x21, "repag": 0x22,
    "pagedown": 0x22, "next": 0x22,
    "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27,
    "print": 0x2C, "scrolllock": 0x91, "pause": 0x13,
}


def parse_shortcut(text):
    """'Ctrl+Shift+H' -> (mods_win32, vk) o None si no se puede registrar.

    Acepta letras, dígitos, F1-F24 y las teclas de _KEYS, con cualquier
    combinación de Ctrl/Alt/Shift/Win. Sin tecla principal o con una tecla
    desconocida devuelve None.
    """
    if not text:
        return None
    parts = [p.strip() for p in str(text).replace("-", "+").split("+") if p.strip()]
    if not parts:
        return None
    mods = 0
    key = None
    for part in parts:
        low = part.lower()
        if low in _MODS:
            mods |= _MODS[low]
        elif key is None:
            key = part
        else:
            return None
    if key is None or not mods:
        return None
    low = key.lower()
    if len(key) == 1 and key.isalnum():
        vk = ord(key.upper())
    elif low.startswith("f") and low[1:].isdigit() and 1 <= int(low[1:]) <= 24:
        vk = 0x6F + int(low[1:])
    elif low in _KEYS:
        vk = _KEYS[low]
    else:
        return None
    return (mods, vk)


def register_hotkey(hwnd, mods, vk, hotkey_id=1):
    """Registra el atajo a nivel de sistema; False si no es Windows o el
    atajo ya lo tiene otra aplicación."""
    if sys.platform != "win32":
        return False
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    ctypes.set_last_error(0)
    ok = bool(user32.RegisterHotKey(
        wintypes.HWND(int(hwnd) or None), int(hotkey_id),
        wintypes.UINT(int(mods) | MOD_NOREPEAT), wintypes.UINT(int(vk))))
    if not ok:
        logging.getLogger(__name__).warning(
            "No se pudo registrar el atajo de ocultar (Windows %d).",
            ctypes.get_last_error())
    return ok


def unregister_hotkey(hwnd, hotkey_id=1):
    if sys.platform != "win32":
        return
    ctypes.windll.user32.UnregisterHotKey(wintypes.HWND(int(hwnd) or None), int(hotkey_id))


def show_server_name(data_dir):
    """Nombre del canal local con el que una segunda copia pide mostrar la
    ventana en marcha (una por perfil, como el bloqueo de instancia)."""
    path = str(data_dir)
    if sys.platform == "win32":
        # QLockFile usa el mismo archivo aunque cambien barras o mayúsculas.
        # La identidad del canal debe seguir la misma regla en Windows.
        path = ntpath.normcase(ntpath.abspath(path))
    return "srb-show-" + hashlib.sha1(
        path.encode("utf-8", "surrogateescape")).hexdigest()[:12]


def request_show_existing(data_dir):
    """Ask the profile's already-running window to show itself."""
    from PySide6.QtNetwork import QLocalSocket

    sock = QLocalSocket()
    sock.connectToServer(show_server_name(data_dir))
    # The server restores on newConnection; it does not read a payload.
    # Waiting for a write races the server closing the accepted socket.
    if sock.waitForConnected(800):
        return True
    logging.getLogger("programme").warning(
        "Recuperación de ventana: conexión local no disponible (%s)", sock.error().name)
    return False


if _QT:

    class _POINT(ctypes.Structure):
        _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


    class _MSG(ctypes.Structure):
        _fields_ = [("hwnd", wintypes.HWND), ("message", wintypes.UINT),
                    ("wParam", wintypes.WPARAM), ("lParam", wintypes.LPARAM),
                    ("time", wintypes.DWORD), ("pt", _POINT)]


def windows_alt_f4(message):
    """Decode plain Alt+F4 headed to this window before Windows closes it.

    Return (matches, repeated). Windows sends Alt+F4 as WM_SYSKEYDOWN and
    Qt deliberately passes it to the system, unlike Ctrl+Alt+F4.
    """
    msg = ctypes.cast(int(message), ctypes.POINTER(_MSG)).contents
    if msg.message != 0x0104 or msg.wParam != 0x73 or not msg.lParam & (1 << 29):
        return False, False
    key_down = ctypes.windll.user32.GetKeyState
    # Leave Ctrl+Alt+F4 and other modifier combinations to their own handlers.
    if any(key_down(key) & 0x8000 for key in (0x10, 0x11, 0x5B, 0x5C)):
        return False, False
    return True, bool(msg.lParam & (1 << 30))


if _QT:

    class _WinHotkeyWindow(QWindow):
        triggered = Signal()

        def __init__(self, hotkey_id):
            super().__init__()
            self.hotkey_id = hotkey_id

        def nativeEvent(self, event_type, message):
            if sys.platform != "win32" or bytes(event_type) != b"windows_generic_MSG":
                return False, 0
            try:
                ptr = int(message)
                if ptr:
                    msg = ctypes.cast(ptr, ctypes.POINTER(_MSG)).contents
                    if msg.message == WM_HOTKEY and msg.wParam == self.hotkey_id:
                        self.triggered.emit()
                        return True, 0
            except (ValueError, TypeError, OSError):
                logging.getLogger(__name__).warning("No se pudo leer el mensaje del atajo global.", exc_info=True)
            return False, 0


if _QT:
    _GlobalHotkeyBase = QObject
else:
    _GlobalHotkeyBase = object


class GlobalHotkey(_GlobalHotkeyBase):
    """Mantiene registrado el atajo configurado y emite triggered al pulsarlo."""

    if _QT:
        triggered = Signal()

    def __init__(self, parent=None, hotkey_id=1041):
        if _QT:
            super().__init__(parent)
        self._window = None
        self._hotkey_id = hotkey_id
        self._hwnd = 0
        self._registered = False

    def receiver_handle(self):
        """Use a hidden, persistent HWND independent of the main window."""
        if not _QT or sys.platform != "win32":
            return 0
        if self._window is None:
            self._window = _WinHotkeyWindow(self._hotkey_id)
            self._window.triggered.connect(self.triggered)
            self._window.create()
        return int(self._window.winId())

    def configure(self, hwnd, shortcut_text):
        """Registra shortcut_text ('Ctrl+Shift+H') para hwnd. Devuelve True si
        el atajo quedó activo; False si no es Windows, el texto no sirve o el
        atajo ya lo usa otra aplicación. Siempre libera el atajo anterior."""
        if self._registered:
            unregister_hotkey(self._hwnd, self._hotkey_id)
            self._registered = False
        self._hwnd = int(hwnd)
        parsed = parse_shortcut(shortcut_text)
        if parsed is None:
            return False
        self._registered = register_hotkey(self._hwnd, parsed[0], parsed[1], self._hotkey_id)
        return self._registered

    def shutdown(self):
        if self._registered:
            unregister_hotkey(self._hwnd, self._hotkey_id)
            self._registered = False
        if self._window is not None:
            self._window.destroy()
            self._window = None
