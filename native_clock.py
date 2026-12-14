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
DEFAULTS = {"enabled": False, "server": "", "servers": [], "interval_minutes": 15}


def server_valid(server):
    try:
        return AVAILABLE and bool(_valid(server.encode("idna")))
    except (UnicodeError, AttributeError):
        return False


def _servers_of(settings):
    servers = settings.get("servers")
    if not isinstance(servers, list):
        servers = []
    servers = [str(host).strip() for host in servers if str(host).strip()]
    preferred = str(settings.get("server") or "").strip()
    if preferred and preferred not in servers:
        servers.insert(0, preferred)
    return servers[:8], (preferred or (servers[0] if servers else ""))


def configure(settings, *, sync_now=False):
    if not AVAILABLE:
        return not settings.get("enabled")
    try:
        servers, preferred = _servers_of(settings)
        encoded = [host.encode("idna") for host in servers]
        if _configure_servers is not None:
            return bool(_configure_servers(bool(settings["enabled"]), b";".join(encoded),
                                           preferred.encode("idna") if preferred else b"",
                                           int(settings["interval_minutes"]) * 60, sync_now))
        return bool(_configure(bool(settings["enabled"]), preferred.encode("idna"),
                               int(settings["interval_minutes"]) * 60, sync_now))
    except (UnicodeError, AttributeError, KeyError, TypeError, ValueError, OverflowError):
        return False


def active_server():
    if _active_server is None:
        return ""
    buf = ctypes.create_string_buffer(256)
    _active_server(buf, len(buf))
    return buf.value.decode("ascii", "replace")


def status():
    if not AVAILABLE:
        return -1, 0, -1
    offset, age = ctypes.c_int64(), ctypes.c_int64()
    code = _status(ctypes.byref(offset), ctypes.byref(age))
    return code, offset.value / 1000, age.value


def _followed_utc():
    if _chain_utc_now is None:
        return None
    utc, delta = ctypes.c_int64(), ctypes.c_int64()
    if _chain_utc_now(ctypes.byref(utc), ctypes.byref(delta)) != 3:
        return None
    return utc.value, delta.value


def offset_us():
    sample = _followed_utc()
    if sample is not None:
        # Network jitter is not a clock change. Keep a separate source marker.
        return int(round(sample[1] / 1_000_000)) * 1_000_000 + 1
    return _offset() if AVAILABLE else 0


def now():
    """Use the synchronized instant, always in this computer's civil zone."""
    sample = _followed_utc()
    if sample is not None:
        return datetime.datetime.fromtimestamp(sample[0] / 1_000_000)
    if not AVAILABLE or not _offset():
        return datetime.datetime.now()
    return datetime.datetime.fromtimestamp(_utc() / 1_000_000)


# El protocolo, la muestra y el cálculo pertenecen al reloj nativo. Este
# adaptador pasa bytes entre el transporte TLS existente y el DLL.
try:
    _chain_config = _lib.srb_chain_clock_configure
    _chain_config.argtypes = (ctypes.c_int, ctypes.c_int, ctypes.c_int)
    _chain_config.restype = None
    _chain_begin = _lib.srb_chain_clock_begin
    _chain_begin.argtypes = (ctypes.c_int,)
    _chain_begin.restype = ctypes.c_uint64
    _chain_end = _lib.srb_chain_clock_disconnect
    _chain_end.argtypes = (ctypes.c_int, ctypes.c_uint64)
    _chain_end.restype = None
    _chain_packet = _lib.srb_chain_clock_packet
    _chain_packet.argtypes = (ctypes.c_void_p, ctypes.c_int)
    _chain_packet.restype = ctypes.c_int
    _chain_read = _lib.srb_chain_clock_accept
    _chain_read.argtypes = (ctypes.c_int, ctypes.c_uint64, ctypes.c_char_p, ctypes.c_int)
    _chain_read.restype = ctypes.c_int
    _chain_now = _lib.srb_chain_clock_now
    _ptr64 = ctypes.POINTER(ctypes.c_int64)
    _chain_now.argtypes = (_ptr64, _ptr64, _ptr64)
    _chain_now.restype = ctypes.c_int
    _chain_cfg = _lib.srb_chain_clock_config
    _chain_cfg.argtypes = (ctypes.POINTER(ctypes.c_int),) * 3
    _chain_cfg.restype = None
except AttributeError:
    _chain_config = _chain_begin = _chain_end = _chain_packet = _chain_read = _chain_now = _chain_cfg = None

try:
    _configure_servers = _lib.srb_clock_ntp_configure_servers
    _configure_servers.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int, ctypes.c_int)
    _configure_servers.restype = ctypes.c_int
    _active_server = _lib.srb_clock_ntp_active_server
    _active_server.argtypes = (ctypes.c_char_p, ctypes.c_int)
    _active_server.restype = ctypes.c_int
except AttributeError:
    _configure_servers = _active_server = None

try:
    _chain_utc_now = _lib.srb_chain_clock_utc_now
    _chain_utc_now.argtypes = (_ptr64, _ptr64)
    _chain_utc_now.restype = ctypes.c_int
except (AttributeError, NameError):
    _chain_utc_now = None

CHAIN_AVAILABLE = _chain_config is not None and _chain_utc_now is not None
CHAIN_DEFAULTS = {"send": False, "follow": False, "source": -1}


def configure_chain(settings, candidates):
    if not CHAIN_AVAILABLE:
        return
    chosen = settings.get("source", -1)
    if chosen == -1 and len(candidates) == 1:
        chosen = next(iter(candidates))
    elif type(chosen) is not int or chosen not in range(10):
        chosen = -1
    _chain_config(bool(settings.get("send")), bool(settings.get("follow")), int(chosen))


def chain_session(index):
    return _chain_begin(index) if CHAIN_AVAILABLE and index is not None else 0


def chain_disconnect(index, session):
    if session:
        _chain_end(index, session)


def chain_packet():
    if not CHAIN_AVAILABLE:
        return b""
    buf = ctypes.create_string_buffer(24)
    size = _chain_packet(buf, len(buf))
    return buf.raw[:size]


def chain_accept(index, session, packet):
    return bool(session and _chain_read(index, session, packet, len(packet)))


def chain_config():
    """Configuración aplicada de la cadena: (envía, sigue, fuente)."""
    if not CHAIN_AVAILABLE:
        return False, False, -1
    send, follow, source = ctypes.c_int(), ctypes.c_int(), ctypes.c_int()
    _chain_cfg(ctypes.byref(send), ctypes.byref(follow), ctypes.byref(source))
    return bool(send.value), bool(follow.value), source.value


def chain_status():
    if not CHAIN_AVAILABLE:
        return 0, 0.0
    delta = ctypes.c_int64()
    code = _chain_now(None, ctypes.byref(delta), None)
    return code, delta.value / 1000
