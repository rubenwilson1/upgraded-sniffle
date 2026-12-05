"""Salida de audio nativa sobre PortAudio (audio_io.cpp); sounddevice queda de
respaldo. La biblioteca carga PortAudio dinámicamente: la DLL empaquetada con
sounddevice en el instalador o la del sistema. Los ids de dispositivo son los
índices de PortAudio, los mismos que expone sounddevice."""
import ctypes
import os

import numpy as np

from native_mixer import _lib, _FLOAT_PTR

paOutputUnderflowed = -9981


def _prepare():
    if _lib is None:
        return False
    try:
        _lib.srb_audio_load.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_size_t]
        _lib.srb_audio_load.restype = ctypes.c_int
        _lib.srb_audio_device_count.argtypes = []
        _lib.srb_audio_device_count.restype = ctypes.c_int
        _lib.srb_audio_default_output.argtypes = []
        _lib.srb_audio_default_output.restype = ctypes.c_int
        _lib.srb_audio_device_info.argtypes = [
            ctypes.c_int, ctypes.c_char_p, ctypes.c_size_t,
            ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_double), ctypes.c_char_p, ctypes.c_size_t]
        _lib.srb_audio_device_info.restype = ctypes.c_int
        _lib.srb_audio_output_open.argtypes = [
            ctypes.c_int, ctypes.c_double, ctypes.c_int, ctypes.c_ulong,
            ctypes.c_double, ctypes.c_int, ctypes.c_char_p, ctypes.c_size_t]
        _lib.srb_audio_output_open.restype = ctypes.c_void_p
        _lib.srb_audio_output_start.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t]
        _lib.srb_audio_output_start.restype = ctypes.c_int
        _lib.srb_audio_output_write.argtypes = [ctypes.c_void_p, _FLOAT_PTR, ctypes.c_ulong]
        _lib.srb_audio_output_write.restype = ctypes.c_int
        _lib.srb_audio_output_active.argtypes = [ctypes.c_void_p]
        _lib.srb_audio_output_active.restype = ctypes.c_int
        _lib.srb_audio_output_close.argtypes = [ctypes.c_void_p, ctypes.c_int]
        _lib.srb_audio_output_close.restype = None
        _lib.srb_audio_stream_open_cb.argtypes = [
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            ctypes.c_double, ctypes.c_ulong, ctypes.c_double, ctypes.c_int,
            ctypes.c_int, ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t]
        _lib.srb_audio_stream_open_cb.restype = ctypes.c_void_p
        return True
    except AttributeError:
        return False


HAS_NATIVE = _prepare()


def load(path=None):
    """Carga PortAudio; con path solo para pruebas. Devuelve True si está lista."""
    if not HAS_NATIVE:
        return False
    errbuf = ctypes.create_string_buffer(256)
    return bool(_lib.srb_audio_load(
        os.fsencode(path) if path else None, errbuf, len(errbuf)))


def default_output_device():
    if not HAS_NATIVE:
        return -1
    return _lib.srb_audio_default_output()


def devices():
    """Lista de dispositivos: (índice, nombre, hostapi, entradas, salidas, sr)."""
    if not HAS_NATIVE or not load():
        return []
    count = _lib.srb_audio_device_count()
    out = []
    name = ctypes.create_string_buffer(256)
    host = ctypes.create_string_buffer(64)
    for index in range(max(0, count)):
        max_in = ctypes.c_int()
        max_out = ctypes.c_int()
        rate = ctypes.c_double()
        if _lib.srb_audio_device_info(index, name, len(name), ctypes.byref(max_in),
                                      ctypes.byref(max_out), ctypes.byref(rate), host, len(host)):
            out.append({
                "index": index,
                "name": name.value.decode("utf-8", "replace"),
                "hostapi": host.value.decode("utf-8", "replace"),
                "max_input_channels": max_in.value,
                "max_output_channels": max_out.value,
                "default_samplerate": rate.value,
            })
    return out


class NativeOutputStream:
    """Stream bloqueante de salida con la misma cara que sd.OutputStream para
    el bucle del deck: start/stop/abort/close y write() -> underflow."""

    def __init__(self, device, samplerate, channels, blocksize=1024, latency=0.5,
                 wasapi_autoconvert=True):
        if not HAS_NATIVE:
            raise OSError("audio nativo no disponible")
        self.channels = channels
        if wasapi_autoconvert:
            # La estructura WASAPI solo es válida para dispositivos WASAPI
            wasapi_autoconvert = any(
                d["index"] == int(device) and "WASAPI" in d["hostapi"].upper()
                for d in devices())
        errbuf = ctypes.create_string_buffer(256)
        handle = _lib.srb_audio_output_open(
            int(device), float(samplerate), int(channels), int(blocksize),
            float(latency), int(bool(wasapi_autoconvert)), errbuf, len(errbuf))
        if not handle:
            raise OSError(errbuf.value.decode("utf-8", "replace") or "no se pudo abrir la salida")
        self._handle = handle
        self._started = False

    def start(self):
        errbuf = ctypes.create_string_buffer(256)
        rc = _lib.srb_audio_output_start(self._handle, errbuf, len(errbuf))
        if rc != 0:
            raise OSError(errbuf.value.decode("utf-8", "replace") or f"Pa_StartStream: {rc}")
        self._started = True

    def write(self, block):
        """Escribe un bloque float32 (tramas, 2); en mono manda el canal izquierdo,
        como hacía el camino sounddevice. Devuelve True si hubo corte de búfer."""
        block = np.require(block, dtype=np.float32, requirements=["C", "A"])
        if block.ndim != 2:
            raise ValueError("bloque de audio inesperado")
        if self.channels == 1:
            data = np.ascontiguousarray(block[:, :1])
        else:
            data = block[:, :2]
        rc = _lib.srb_audio_output_write(
            self._handle, data.ctypes.data_as(_FLOAT_PTR), len(data))
        if rc == paOutputUnderflowed:
            return True
        if rc != 0:
            raise OSError(f"Pa_WriteStream: {rc}")
        return False

    def active(self):
        return bool(_lib.srb_audio_output_active(self._handle))

    def stop(self):
        if self._handle and self._started:
            self.close()

    def abort(self):
        if self._handle:
            _lib.srb_audio_output_close(self._handle, 1)
            self._handle = None
            self._started = False

    def close(self):
        if self._handle:
            _lib.srb_audio_output_close(self._handle, 0)
            self._handle = None
            self._started = False

    def __del__(self):
        handle = getattr(self, "_handle", None)
        if handle:
            _lib.srb_audio_output_close(handle, 1)
            self._handle = None

CB_PLAYBACK_QUEUE = 0
CB_CAPTURE_QUEUE = 1
CB_MONITOR_MONO = 2
CB_MONITOR_STEREO = 3


def _wasapi_flag(device):
    return any(d["index"] == int(device) and "WASAPI" in d["hostapi"].upper()
               for d in devices())


class NativeCallbackStream:
    """Stream PortAudio por callback alimentado por una cola nativa
    (NativePlaybackQueue, NativeCaptureQueue o monitor): sin Python por bloque.
    Misma cara que el stream de sounddevice para el gestor: start/stop/close."""

    def __init__(self, *, input_device=-1, output_device=-1, channels_in=0,
                 channels_out=0, samplerate, blocksize=0, latency=0.05,
                 callback_kind=CB_PLAYBACK_QUEUE, queue):
        if not HAS_NATIVE:
            raise OSError("audio nativo no disponible")
        if queue is None or not getattr(queue, "handle", None):
            raise ValueError("cola nativa requerida")
        self._queue = queue  # mantiene viva la cola mientras viva el stream
        if output_device >= 0:
            wasapi = _wasapi_flag(output_device)
        elif input_device >= 0:
            wasapi = _wasapi_flag(input_device)
        else:
            wasapi = False
        errbuf = ctypes.create_string_buffer(256)
        handle = _lib.srb_audio_stream_open_cb(
            int(input_device), int(output_device), int(channels_in), int(channels_out),
            float(samplerate), int(blocksize), float(latency), int(wasapi),
            int(callback_kind), ctypes.c_void_p(queue.handle), errbuf, len(errbuf))
        if not handle:
            raise OSError(errbuf.value.decode("utf-8", "replace") or "no se pudo abrir el stream")
        self._handle = handle
        self._started = False

    def start(self):
        errbuf = ctypes.create_string_buffer(256)
        rc = _lib.srb_audio_output_start(self._handle, errbuf, len(errbuf))
        if rc != 0:
            raise OSError(errbuf.value.decode("utf-8", "replace") or f"Pa_StartStream: {rc}")
        self._started = True

    def stop(self):
        self.close()

    def abort(self):
        self.close()

    def close(self):
        if self._handle:
            _lib.srb_audio_output_close(self._handle, 1)
            self._handle = None
            self._started = False

    def active(self):
        return bool(self._handle) and bool(_lib.srb_audio_output_active(self._handle))

    def __del__(self):
        handle = getattr(self, "_handle", None)
        if handle:
            _lib.srb_audio_output_close(handle, 1)
            self._handle = None
