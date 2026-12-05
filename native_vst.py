"""Orquestación VST nativa (vst_orchestrator.cpp): puentes y cadenas sobre las
tuberías de los procesos host. Python sigue creando los procesos (subprocess) y
leyendo su stderr; el hilo trabajador, las colas, los tiempos de espera y la
cadena (ganancias, techo, picos) viven en C++. Si la biblioteca no trae las
funciones nuevas, todo devuelve None y vst_bridge/vst_chain usan el camino
Python de siempre."""
import ctypes
import sys

import numpy as np

import native_mixer

_lib = native_mixer._lib
_F = ctypes.POINTER(ctypes.c_float)
_SZ = ctypes.c_size_t
_D = ctypes.c_double

HAS_NATIVE = _lib is not None and hasattr(_lib, "srb_vstb_open")

if HAS_NATIVE:
    _lib.srb_vstb_open.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int]
    _lib.srb_vstb_open.restype = ctypes.c_void_p
    _lib.srb_vstb_close.argtypes = [ctypes.c_void_p]
    _lib.srb_vstb_close.restype = None
    _lib.srb_vstb_process.argtypes = [ctypes.c_void_p, _F, _SZ, _D]
    _lib.srb_vstb_process.restype = ctypes.c_int
    _lib.srb_vstb_param.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint,
                                    ctypes.c_float, _D, ctypes.c_char_p, _SZ,
                                    ctypes.POINTER(_SZ)]
    _lib.srb_vstb_param.restype = ctypes.c_int
    _lib.srb_vstb_failed.argtypes = [ctypes.c_void_p]
    _lib.srb_vstb_failed.restype = ctypes.c_int
    _lib.srb_vstb_missed.argtypes = [ctypes.c_void_p]
    _lib.srb_vstb_missed.restype = ctypes.c_int
    _lib.srb_vstb_last_error.argtypes = [ctypes.c_void_p, ctypes.c_char_p, _SZ]
    _lib.srb_vstb_last_error.restype = ctypes.c_int
    _lib.srb_vstch_create.argtypes = [_D]
    _lib.srb_vstch_create.restype = ctypes.c_void_p
    _lib.srb_vstch_destroy.argtypes = [ctypes.c_void_p]
    _lib.srb_vstch_destroy.restype = None
    _lib.srb_vstch_clear.argtypes = [ctypes.c_void_p]
    _lib.srb_vstch_clear.restype = None
    _lib.srb_vstch_add.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    _lib.srb_vstch_add.restype = ctypes.c_int
    _lib.srb_vstch_replace.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
    _lib.srb_vstch_replace.restype = ctypes.c_int
    _lib.srb_vstch_set_gains.argtypes = [ctypes.c_void_p, _D, _D, ctypes.c_int, _D]
    _lib.srb_vstch_set_gains.restype = None
    _lib.srb_vstch_process.argtypes = [ctypes.c_void_p, _F, _SZ]
    _lib.srb_vstch_process.restype = ctypes.c_int
    _lib.srb_vstch_peaks.argtypes = [ctypes.c_void_p, ctypes.POINTER(_D)]
    _lib.srb_vstch_peaks.restype = None
    _lib.srb_vstch_reset_peaks.argtypes = [ctypes.c_void_p]
    _lib.srb_vstch_reset_peaks.restype = None
    _lib.srb_vstch_failed_mask.argtypes = [ctypes.c_void_p]
    _lib.srb_vstch_failed_mask.restype = ctypes.c_uint64


def open_bridge(process):
    """Crea el puente nativo sobre las tuberías de un subprocess ya abierto.
    None si no hay biblioteca nativa. Los handles prestados NO se cierran aquí:
    en Windows se duplican (y el duplicado sí lo cierra el C++); en POSIX se
    usan los fd tal cual."""
    if not HAS_NATIVE or process is None:
        return None
    if sys.platform == "win32":
        import _winapi
        import msvcrt
        current = _winapi.GetCurrentProcess()

        def duplicate(pipe):
            return _winapi.DuplicateHandle(current, msvcrt.get_osfhandle(pipe.fileno()),
                                           current, 0, False, _winapi.DUPLICATE_SAME_ACCESS)
        try:
            reader = duplicate(process.stdout)
            try:
                writer = duplicate(process.stdin)
            except Exception:
                _winapi.CloseHandle(reader)
                raise
        except Exception:
            return None
        handle = _lib.srb_vstb_open(ctypes.c_void_p(reader), ctypes.c_void_p(writer), 1)
        if not handle:
            _winapi.CloseHandle(reader)
            _winapi.CloseHandle(writer)
            return None
        return handle
    try:
        reader = process.stdout.fileno()
        writer = process.stdin.fileno()
    except Exception:
        return None
    return _lib.srb_vstb_open(ctypes.c_void_p(reader), ctypes.c_void_p(writer), 0) or None


def close_bridge(handle):
    """Para el trabajador nativo y libera el puente. El proceso host debe estar
    muerto o a punto: un trabajador bloqueado en E/S sale al romperse la tubería."""
    if HAS_NATIVE and handle:
        _lib.srb_vstb_close(handle)


def bridge_process(handle, block, timeout):
    """Procesa el bloque (frames,2) float32 en el sitio. True si se procesó."""
    return bool(_lib.srb_vstb_process(handle, block.ctypes.data_as(_F),
                                      len(block), float(timeout)))


def bridge_failed(handle):
    return bool(_lib.srb_vstb_failed(handle))


def bridge_missed(handle):
    return int(_lib.srb_vstb_missed(handle))


def bridge_last_error(handle):
    buf = ctypes.create_string_buffer(512)
    _lib.srb_vstb_last_error(handle, buf, len(buf))
    return buf.value.decode("utf-8", errors="replace")


def bridge_param(handle, cmd, index=0, value=0.0, timeout=10.0):
    """Petición VPR1. Devuelve (status, cuerpo) o None si falla en local."""
    cap = 256 * 1024
    for _ in range(2):
        out = ctypes.create_string_buffer(cap)
        needed = _SZ(0)
        status = _lib.srb_vstb_param(handle, cmd, index, float(value), float(timeout),
                                     out, cap, ctypes.byref(needed))
        if status == -2 and needed.value > cap:
            cap = needed.value
            continue
        if status < 0:
            return None
        return status, out.raw[:needed.value]
    return None


def create_chain(bridge_timeout=0.040):
    if not HAS_NATIVE:
        return None
    return _lib.srb_vstch_create(float(bridge_timeout)) or None


def destroy_chain(handle):
    if HAS_NATIVE and handle:
        _lib.srb_vstch_destroy(handle)


def chain_clear(handle):
    _lib.srb_vstch_clear(handle)


def chain_add(handle, bridge_handle):
    return int(_lib.srb_vstch_add(handle, bridge_handle))


def chain_replace(handle, index, bridge_handle):
    return bool(_lib.srb_vstch_replace(handle, index, bridge_handle))


def chain_set_gains(handle, in_db, out_db, protect_peaks, ceiling_db=-1.0):
    _lib.srb_vstch_set_gains(handle, float(in_db), float(out_db),
                             int(bool(protect_peaks)), float(ceiling_db))


def chain_process(handle, block):
    """Procesa la cadena completa en el sitio. True si algún puente procesó."""
    return bool(_lib.srb_vstch_process(handle, block.ctypes.data_as(_F), len(block)))


def chain_peaks(handle):
    out = (_D * 4)()
    _lib.srb_vstch_peaks(handle, out)
    return tuple(out)


def chain_failed_mask(handle):
    return int(_lib.srb_vstch_failed_mask(handle))
