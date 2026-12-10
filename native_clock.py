"""Enlace de la interfaz Python con el reloj interno en C++."""
import ctypes
import datetime

from native_mixer import _lib

try:
    _valid = _lib.srb_clock_ntp_server_valid
    _valid.argtypes = (ctypes.c_char_p,)
    _valid.restype = ctypes.c_int
    _configure = _lib.srb_clock_ntp_configure
    _configure.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_int)
    _configure.restype = ctypes.c_int
    _status = _lib.srb_clock_ntp_status
    _status.argtypes = (ctypes.POINTER(ctypes.c_int64), ctypes.POINTER(ctypes.c_int64))
    _status.restype = ctypes.c_int
    _utc = _lib.srb_clock_utc_us
    _utc.argtypes = ()
    _utc.restype = ctypes.c_int64
    _offset = _lib.srb_clock_offset_us
    _offset.argtypes = ()
    _offset.restype = ctypes.c_int64
except AttributeError:
    _valid = _configure = _status = _offset = _utc = None

AVAILABLE = _configure is not None
DEFAULTS = {"enabled": False, "server": "", "interval_minutes": 15}


def server_valid(server):
    try:
        return AVAILABLE and bool(_valid(server.encode("idna")))
    except (UnicodeError, AttributeError):
        return False


def configure(settings, *, sync_now=False):
    if not AVAILABLE:
        return not settings.get("enabled")
    try:
        return bool(_configure(bool(settings["enabled"]), settings["server"].encode("idna"),
                               int(settings["interval_minutes"]) * 60, sync_now))
    except (UnicodeError, AttributeError, KeyError, TypeError, ValueError, OverflowError):
        return False


def status():
    if not AVAILABLE:
        return -1, 0, -1
    offset, age = ctypes.c_int64(), ctypes.c_int64()
    code = _status(ctypes.byref(offset), ctypes.byref(age))
    return code, offset.value / 1000, age.value


def offset_us():
    return _offset() if AVAILABLE else 0


def now():
    """Hora civil del automatizador, en la zona local; sin corrección por defecto."""
    if not offset_us():
        return datetime.datetime.now()
    return datetime.datetime.fromtimestamp(_utc() / 1_000_000)
