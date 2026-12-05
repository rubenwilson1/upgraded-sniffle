"""FASE 5a — Envoltura Python de la fachada de sesión C++ (srb_session).

Una sesión posee la configuración y la parrilla de eventos como JSON en C++,
con persistencia atómica y consulta de vencimientos. Es el contrato que la
futura GUI Qt consumirá; desde Python lo ejerce la suite de pruebas.
"""
import ctypes
import datetime
import os

import native_json

_lib = native_json._lib  # misma biblioteca compartida


class _Stamp(ctypes.Structure):
    _fields_ = [("hour", ctypes.c_int32), ("minute", ctypes.c_int32),
                ("second", ctypes.c_int32), ("weekday", ctypes.c_int32),
                ("ymd", ctypes.c_int32)]


def _prepare():
    if _lib is None:
        return False
    try:
        _lib.srb_session_create.argtypes = []
        _lib.srb_session_create.restype = ctypes.c_void_p
        _lib.srb_session_destroy.argtypes = [ctypes.c_void_p]
        _lib.srb_session_destroy.restype = None
        _lib.srb_session_config_load.argtypes = [
            ctypes.c_void_p, ctypes.c_char_p,
            ctypes.c_char_p, ctypes.c_size_t]
        _lib.srb_session_config_load.restype = ctypes.c_int
        _lib.srb_session_config_save.argtypes = [
            ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int32,
            ctypes.c_char_p, ctypes.c_size_t]
        _lib.srb_session_config_save.restype = ctypes.c_int
        _lib.srb_session_config_set_json.argtypes = [
            ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t,
            ctypes.c_char_p, ctypes.c_size_t]
        _lib.srb_session_config_set_json.restype = ctypes.c_int
        _lib.srb_session_config_json.argtypes = [
            ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int64]
        _lib.srb_session_config_json.restype = ctypes.c_int64
        _lib.srb_session_events_set_json.argtypes = [
            ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t,
            ctypes.c_char_p, ctypes.c_size_t]
        _lib.srb_session_events_set_json.restype = ctypes.c_int
        _lib.srb_session_events_json.argtypes = [
            ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int64]
        _lib.srb_session_events_json.restype = ctypes.c_int64
        _lib.srb_session_events_due.argtypes = [
            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int32,
            ctypes.POINTER(ctypes.c_int32), ctypes.c_int32]
        _lib.srb_session_events_due.restype = ctypes.c_int32
        return True
    except AttributeError:
        return False


HAS_NATIVE = _prepare()


def _read_out(call):
    """Patrón de los volcados JSON: sondear tamaño y reservar."""
    needed = call(None, 0)
    if needed >= 0:
        return b""
    buf = ctypes.create_string_buffer(-needed)
    got = call(buf, -needed)
    if got < 0:
        raise RuntimeError("srb_session: el volcado cambió de tamaño")
    return buf.raw[:got]


class NativeSession:
    """Sesión C++: configuración + parrilla de eventos como DOM JSON."""

    def __init__(self):
        if not HAS_NATIVE:
            raise RuntimeError("srb_audio no exporta la fachada de sesión")
        self._h = _lib.srb_session_create()
        if not self._h:
            raise MemoryError("srb_session_create")
        self._err = ctypes.create_string_buffer(256)

    def close(self):
        if getattr(self, "_h", None):
            _lib.srb_session_destroy(self._h)
            self._h = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    def _error(self):
        return self._err.value.decode("utf-8", "replace")

    # ---- configuración ----

    def config_load(self, path):
        raw = os.fsencode(path)
        if not _lib.srb_session_config_load(self._h, raw, self._err, len(self._err)):
            raise ValueError(self._error())

    def config_save(self, path, indent=4):
        raw = os.fsencode(path)
        if not _lib.srb_session_config_save(self._h, raw, indent, self._err, len(self._err)):
            raise ValueError(self._error())

    @property
    def config(self):
        return native_json.loads(_read_out(
            lambda buf, cap: _lib.srb_session_config_json(self._h, buf, cap)))

    @config.setter
    def config(self, value):
        text = native_json.dumps(value)
        raw = text.encode("utf-8")
        if not _lib.srb_session_config_set_json(self._h, raw, len(raw),
                                                self._err, len(self._err)):
            raise ValueError(self._error())

    # ---- parrilla de eventos ----

    @property
    def events(self):
        return native_json.loads(_read_out(
            lambda buf, cap: _lib.srb_session_events_json(self._h, buf, cap)))

    @events.setter
    def events(self, value):
        text = native_json.dumps(value)
        raw = text.encode("utf-8")
        if not _lib.srb_session_events_set_json(self._h, raw, len(raw),
                                                self._err, len(self._err)):
            raise ValueError(self._error())

    def events_due(self, second_key, previous_second=None):
        """Índices de eventos que vencen (misma regla que native_scheduler).

        second_key y previous_second son datetime; previous_second puede ser
        None (primer latido). Devuelve índices sobre la lista de eventos,
        en orden.
        """
        due = [second_key]
        if previous_second is not None:
            elapsed = int((second_key - previous_second).total_seconds())
            if 1 < elapsed <= 60:
                due = [previous_second + datetime.timedelta(seconds=n)
                       for n in range(1, elapsed + 1)]
        stamps = [_Stamp(st.hour, st.minute, st.second, st.weekday(),
                         st.year * 10000 + st.month * 100 + st.day)
                  for st in due]
        stamps_arr = (_Stamp * len(stamps))(*stamps)
        n_events = len(self.events)
        out = (ctypes.c_int32 * max(1, n_events))()
        rc = _lib.srb_session_events_due(self._h, stamps_arr, len(stamps),
                                         out, max(1, n_events))
        if rc < 0:
            raise RuntimeError("srb_session_events_due")
        return [out[i] for i in range(rc)]
