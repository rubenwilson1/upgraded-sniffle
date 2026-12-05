"""Cadena de efectos de canal nativa (channel_fx.cpp): puerta, chorus, flanger,
delay y reverb principal + reverb de monitor, con el estado en C++ y una sola
llamada por bloque. Si la biblioteca no trae las funciones nuevas, todo
devuelve None y el hilo de entrada usa el camino Python de siempre."""
import ctypes

import numpy as np

import native_mixer

_lib = native_mixer._lib
_F = ctypes.POINTER(ctypes.c_float)
_SZ = ctypes.c_size_t
_D = ctypes.c_double

HAS_NATIVE = _lib is not None and hasattr(_lib, "srb_chan_create")

if HAS_NATIVE:
    _lib.srb_chan_create.argtypes = [ctypes.c_int]
    _lib.srb_chan_create.restype = ctypes.c_void_p
    _lib.srb_chan_destroy.argtypes = [ctypes.c_void_p]
    _lib.srb_chan_destroy.restype = None
    _lib.srb_chan_set_sample_rate.argtypes = [ctypes.c_void_p, ctypes.c_int]
    _lib.srb_chan_set_sample_rate.restype = None
    _lib.srb_chan_set_gate.argtypes = [ctypes.c_void_p, ctypes.c_int] + [_D] * 5
    _lib.srb_chan_set_gate.restype = None
    _lib.srb_chan_set_mod.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int] + [_D] * 5
    _lib.srb_chan_set_mod.restype = None
    _lib.srb_chan_set_delay.argtypes = [ctypes.c_void_p, ctypes.c_int] + [_D] * 4
    _lib.srb_chan_set_delay.restype = None
    _lib.srb_chan_set_reverb.argtypes = [ctypes.c_void_p, ctypes.c_int] + [_D] * 5
    _lib.srb_chan_set_reverb.restype = None
    _lib.srb_chan_process.argtypes = [ctypes.c_void_p, _F, _SZ, _F, _F, _F, _F]
    _lib.srb_chan_process.restype = None


class NativeChannelChain:
    """Mirror nativo de ChannelDSPProcessor + la reverb de monitor del hilo."""

    def __init__(self, sample_rate=44100):
        self._handle = _lib.srb_chan_create(int(sample_rate)) if HAS_NATIVE else None
        self._sample_rate = int(sample_rate)
        self._sig = None

    @property
    def available(self):
        return self._handle is not None

    def set_sample_rate(self, sample_rate):
        sample_rate = int(sample_rate)
        if sample_rate != self._sample_rate:
            self._sample_rate = sample_rate
            _lib.srb_chan_set_sample_rate(self._handle, sample_rate)

    def sync(self, processor):
        """Empuja parámetros solo si cambiaron. Devuelve False si no hay nativo."""
        if not self._handle:
            return False
        g = processor.noise_gate
        c = processor.stereo_chorus
        f = processor.stereo_flanger
        d = processor.stereo_delay
        r = processor.stereo_reverb
        sig = (
            bool(getattr(g, "enabled", False)), float(g.threshold_db), float(g.attack_ms),
            float(g.hold_ms), float(g.release_ms), float(g.reduction_db),
            bool(getattr(c, "enabled", False)), float(c.rate), float(c.depth),
            float(c.delay), float(c.width), float(c.mix),
            bool(getattr(f, "enabled", False)), float(f.rate), float(f.depth),
            float(f.delay), float(f.width), float(f.mix),
            bool(getattr(d, "enabled", False)), float(d.delay_left_ms), float(d.delay_right_ms),
            float(d.feedback), float(d.mix),
            bool(getattr(r, "enabled", False)), float(r.predelay_ms), float(r.decay_time),
            float(r.damping), float(r.width), float(r.mix),
        )
        if sig == self._sig:
            return True
        h = self._handle
        _lib.srb_chan_set_gate(h, sig[0], *sig[1:6])
        _lib.srb_chan_set_mod(h, 0, sig[6], *sig[7:12])
        _lib.srb_chan_set_mod(h, 1, sig[12], *sig[13:18])
        _lib.srb_chan_set_delay(h, sig[18], *sig[19:23])
        _lib.srb_chan_set_reverb(h, sig[23], *sig[24:29])
        self._sig = sig
        return True

    def process(self, block):
        """Devuelve (wet, none, delay, reverb) float32 (n,2), o None si no hay nativo."""
        if not self._handle:
            return None
        data = np.ascontiguousarray(block, dtype=np.float32)
        if data.ndim != 2 or data.shape[1] != 2 or not len(data):
            return None
        ptr = _F
        wet = np.empty_like(data)
        v_none = np.empty_like(data)
        v_delay = np.empty_like(data)
        v_reverb = np.empty_like(data)
        _lib.srb_chan_process(
            self._handle, data.ctypes.data_as(ptr), len(data),
            wet.ctypes.data_as(ptr), v_none.ctypes.data_as(ptr),
            v_delay.ctypes.data_as(ptr), v_reverb.ctypes.data_as(ptr))
        return wet, v_none, v_delay, v_reverb

    def close(self):
        if self._handle:
            _lib.srb_chan_destroy(self._handle)
            self._handle = None
