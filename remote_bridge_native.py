"""Núcleo nativo del puente SRB (Fase 1): emparejamiento y bombeo en C++.

Carga las funciones srb_bridge_* de la misma biblioteca srb_audio que ya usa
native_mixer. Si la biblioteca no existe o no trae el núcleo del puente,
`available()` devuelve False y el servicio sigue usando el camino Python de
remote_bridge.py, sin tocar nada más.

En esta fase el núcleo nativo escucha en TCP plano: la terminación TLS sigue
siendo responsabilidad de un proxy delante (nginx, stunnel...) hasta la Fase 3.
El protocolo de emparejamiento (JSON de una línea + "OK\\n") es idéntico al de
remote_bridge.Bridge, por lo que los extremos actuales no notan la diferencia.
"""
import ctypes
import json
import logging
import time

LOG = logging.getLogger(__name__)

try:
    import native_mixer
except ImportError:  # pragma: no cover - despliegues sin el mezclador
    native_mixer = None

_AUTH_CB = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p,
                            ctypes.c_char_p, ctypes.c_char_p)


def _lib():
    if native_mixer is None:
        return None
    lib = getattr(native_mixer, "_lib", None)
    if lib is None or not hasattr(lib, "srb_bridge_create"):
        return None
    return lib


def available():
    """True solo si el núcleo nativo del puente está cargado y usable."""
    return _lib() is not None


class NativeBridge:
    """Emparejador nativo con la misma semántica que remote_bridge.Bridge."""

    def __init__(self, authorize_user):
        if not callable(authorize_user):
            raise ValueError("Se requiere authorize_user para el puente nativo")
        lib = _lib()
        if lib is None:
            raise RuntimeError("El núcleo nativo del puente no está disponible")
        self._lib = lib

        def _auth(_user_data, name, password):
            try:
                candidate = (name or b"").decode("utf-8", "replace")
                secret = (password or b"").decode("utf-8", "replace")
                return 1 if authorize_user(candidate, secret) else 0
            except Exception:  # la auth nunca debe tumbar el hilo nativo
                LOG.exception("Error validando credenciales del puente")
                return 0

        self._auth_cb = _AUTH_CB(_auth)  # referencia viva mientras viva el motor
        lib.srb_bridge_create.argtypes = [_AUTH_CB, ctypes.c_void_p]
        lib.srb_bridge_create.restype = ctypes.c_void_p
        lib.srb_bridge_listen.argtypes = [ctypes.c_void_p, ctypes.c_char_p,
                                          ctypes.c_uint]
        lib.srb_bridge_listen.restype = ctypes.c_int
        lib.srb_bridge_port.argtypes = [ctypes.c_void_p]
        lib.srb_bridge_port.restype = ctypes.c_uint
        lib.srb_bridge_snapshot.argtypes = [ctypes.c_void_p, ctypes.c_char_p,
                                            ctypes.c_size_t]
        lib.srb_bridge_snapshot.restype = ctypes.c_int
        lib.srb_bridge_stop.argtypes = [ctypes.c_void_p]
        lib.srb_bridge_stop.restype = None
        lib.srb_bridge_destroy.argtypes = [ctypes.c_void_p]
        lib.srb_bridge_destroy.restype = None
        self._engine = lib.srb_bridge_create(self._auth_cb, None)
        if not self._engine:
            raise RuntimeError("No se pudo crear el motor nativo del puente")

    def listen(self, host, port):
        ok = self._lib.srb_bridge_listen(
            self._engine, (host or "").encode("ascii", "replace"),
            int(port))
        if not ok:
            raise OSError(f"El núcleo nativo no pudo escuchar en {host}:{port}")
        return self._lib.srb_bridge_port(self._engine)

    def snapshot(self):
        size = self._lib.srb_bridge_snapshot(self._engine, None, 0)
        if size <= 0:
            return {"connections": [], "pending": 0, "total_bytes": 0}
        buffer = ctypes.create_string_buffer(size + 1)
        self._lib.srb_bridge_snapshot(self._engine, buffer, size + 1)
        return json.loads(buffer.value.decode("utf-8"))

    def stop(self):
        if self._engine:
            self._lib.srb_bridge_stop(self._engine)

    def close(self):
        if self._engine:
            self._lib.srb_bridge_stop(self._engine)
            self._lib.srb_bridge_destroy(self._engine)
            self._engine = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def serve_native(args, snapshot_interval=60.0):
    """Bucle del servicio con el núcleo nativo (TCP plano; TLS va delante).

    Mantiene el mismo contrato que remote_bridge.run: mismas credenciales,
    mismo protocolo de emparejamiento y mismo formato de snapshot.
    """
    from remote_bridge_credentials import Credentials
    credentials = Credentials(args.credentials_dir)
    with NativeBridge(credentials.authorize_user) as bridge:
        bound = bridge.listen(args.host, args.port)
        LOG.warning(
            "Puente nativo escuchando en %s:%s SIN TLS: termina TLS en un "
            "proxy delante hasta la Fase 3 del port", args.host, bound)
        try:
            while True:
                time.sleep(snapshot_interval)
                LOG.info("Puente nativo: %s", bridge.snapshot())
        except KeyboardInterrupt:
            LOG.info("Deteniendo puente nativo")
