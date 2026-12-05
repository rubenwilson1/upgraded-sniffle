"""Sesión de encoder nativa multiplataforma; el código Python sigue como respaldo.

La orquestación del encoder (conexión TCP, handshake Icecast/Shoutcast, bombeo
del audio codificado y actualización de metadatos) vive en encoder_session.cpp.
En Windows los caminos antiguos (srb_encoder_handshake/srb_encoded_send) quedan
en la biblioteca pero Encoder prefiere esta sesión, que además funciona en
Linux/macOS. Si la biblioteca falta o es antigua, HAS_NATIVE es False y
stream_encoder usa el camino Python de siempre."""
import ctypes
import os

from native_mixer import _lib

SRB_ENC_OK = 0
SRB_ENC_REJECTED = 5

_Observe = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_size_t)


def _prepare():
    if _lib is None:
        return False
    try:
        _lib.srb_enc_session_create.argtypes = []
        _lib.srb_enc_session_create.restype = ctypes.c_void_p
        _lib.srb_enc_session_destroy.argtypes = [ctypes.c_void_p]
        _lib.srb_enc_session_destroy.restype = None
        _lib.srb_enc_session_close.argtypes = [ctypes.c_void_p]
        _lib.srb_enc_session_close.restype = None
        _lib.srb_enc_session_is_connected.argtypes = [ctypes.c_void_p]
        _lib.srb_enc_session_is_connected.restype = ctypes.c_int
        _lib.srb_enc_session_open.argtypes = [
            ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int, ctypes.c_int,
            ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p,
            ctypes.c_char_p, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            ctypes.c_uint, ctypes.c_uint,
            ctypes.POINTER(ctypes.c_int), ctypes.c_char_p, ctypes.c_size_t]
        _lib.srb_enc_session_open.restype = ctypes.c_int
        _lib.srb_enc_session_pump_fd.argtypes = [
            ctypes.c_void_p, ctypes.c_void_p, _Observe, ctypes.POINTER(ctypes.c_ulong)]
        _lib.srb_enc_session_pump_fd.restype = ctypes.c_int
        _lib.srb_enc_metadata_update.argtypes = [
            ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p,
            ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint,
            ctypes.c_char_p, ctypes.c_size_t]
        _lib.srb_enc_metadata_update.restype = ctypes.c_int
        return True
    except AttributeError:
        return False


HAS_NATIVE = _prepare()


class NativeSession:
    """Ciclo de vida nativo de la conexión de un encoder."""

    def __init__(self, shoutcast=False):
        self._shoutcast = bool(shoutcast)
        self._handle = _lib.srb_enc_session_create()
        if not self._handle:
            raise MemoryError("srb_enc_session_create")
        self._observe = None

    def __del__(self):
        handle = getattr(self, "_handle", None)
        if handle:
            _lib.srb_enc_session_destroy(handle)
            self._handle = None

    def open(self, *, host, port, user, password, mount, name, content_type,
             bitrate, sample_rate, channels, connect_timeout=5.0, io_timeout=10.0):
        """Devuelve (ok, http_code, error). http_code solo tiene valor en rechazo."""
        if not self._handle:
            return False, None, "sesión nativa cerrada"
        http_code = ctypes.c_int()
        errbuf = ctypes.create_string_buffer(256)
        # Basic de Icecast: base64 sobre UTF-8 (igual que el camino Python).
        # Contraseña Shoutcast y cabeceras: latin1 (igual que el camino Python).
        user_b = str(user).encode("utf-8")
        password_b = (str(password).encode("latin1") if self._shoutcast
                      else str(password).encode("utf-8"))
        result = _lib.srb_enc_session_open(
            self._handle, str(host).encode("ascii"), int(port), int(self._shoutcast),
            user_b, password_b,
            str(mount).encode("latin1"), str(name).encode("latin1"),
            str(content_type).encode("ascii"), int(bitrate), int(sample_rate), int(channels),
            max(1, round(connect_timeout * 1000)), max(1, round(io_timeout * 1000)),
            ctypes.byref(http_code), errbuf, len(errbuf))
        if result == SRB_ENC_OK:
            return True, None, ""
        if result == SRB_ENC_REJECTED:
            code = http_code.value if http_code.value >= 0 else None
            return False, code, ""
        return False, None, errbuf.value.decode("latin1", "replace") or "error de red"

    def pump(self, pipe_file, observe):
        """Bombea stdout del codificador al servidor hasta fin de tubería o error."""
        callback_error = None

        @_Observe
        def deliver(address, size):
            nonlocal callback_error
            try:
                return bool(observe(address, size))
            except BaseException as exc:
                callback_error = exc
                return False

        self._observe = deliver  # mantiene vivo el callback durante la llamada
        try:
            error = ctypes.c_ulong()
            result = _lib.srb_enc_session_pump_fd(
                self._handle, ctypes.c_void_p(pipe_file.fileno()), deliver, ctypes.byref(error))
            if callback_error is not None:
                raise callback_error
            if error.value:
                raise OSError(error.value, os.strerror(error.value))
            if result != 0:
                raise EOFError("El codificador dejó de producir audio")
        finally:
            self._observe = None

    def is_connected(self):
        return bool(self._handle) and bool(_lib.srb_enc_session_is_connected(self._handle))

    def close(self):
        if self._handle:
            _lib.srb_enc_session_close(self._handle)


def metadata_update(shoutcast, *, host, port, user, password, mount, title, timeout=4.0):
    """Actualiza la "canción actual" del servidor; devuelve True si la petición salió."""
    if not HAS_NATIVE:
        return False
    errbuf = ctypes.create_string_buffer(256)
    result = _lib.srb_enc_metadata_update(
        int(shoutcast), str(host).encode("ascii"), int(port),
        str(user).encode("utf-8"), str(password).encode("utf-8"),
        str(mount).encode("utf-8"), str(title).encode("utf-8"),
        max(1, round(timeout * 1000)), errbuf, len(errbuf))
    return result == SRB_ENC_OK
