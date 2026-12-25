"""Mezcla remota nativa (C++): ruteo a destinos, monitor y servidor. Python es la reserva:
si algo falla, el llamador usa el bucle de siempre."""
import ctypes
import os
import sys
from pathlib import Path
import numpy as np
from remote_audio import REMOTE_LISTEN_OUTPUTS

_F = ctypes.POINTER(ctypes.c_float)
_SZ = ctypes.c_size_t
_D = ctypes.c_double
_I32 = ctypes.c_int32
_U64 = ctypes.c_uint64
RECEIVER_COUNT = 10


class _Cfg(ctypes.Structure):
    _fields_ = [("enabled", _I32), ("muted", _I32), ("automatic_active", _I32), ("volume", _D),
                ("monitor_mask", _U64), ("has_envelope", _I32), ("env_elapsed", _D),
                ("env_duration", _D), ("env_entering", _I32)]


_SIG = {
    "srb_rm_abi": (_I32, []),
    "srb_rm_create": (ctypes.c_void_p, [_SZ, ctypes.c_int]),
    "srb_rm_destroy": (None, [ctypes.c_void_p]),
    "srb_rm_route": (None, [ctypes.c_void_p, ctypes.POINTER(_Cfg), ctypes.c_int,
                            ctypes.POINTER(_F), _U64, _D, _D,
                            ctypes.POINTER(_U64), ctypes.POINTER(_F), ctypes.c_int]),
    "srb_rm_route_monitor_priority": (None, [ctypes.c_void_p, ctypes.POINTER(_Cfg), ctypes.c_int,
                            ctypes.POINTER(_F), _U64, _D, _D,
                            ctypes.POINTER(_U64), ctypes.POINTER(_F), ctypes.c_int, ctypes.POINTER(_U64)]),
    "srb_rm_monitor": (None, [ctypes.c_void_p, ctypes.POINTER(_Cfg), ctypes.POINTER(_F),
                              ctypes.POINTER(ctypes.c_int), ctypes.c_int,
                              ctypes.POINTER(_U64), ctypes.c_int,
                              ctypes.POINTER(_F), ctypes.c_int]),
    "srb_rm_server": (None, [_F, ctypes.POINTER(_F), ctypes.POINTER(_F), _F, ctypes.c_int, _SZ]),
}


def _load():
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    name = "srb_audio.dll" if sys.platform == "win32" else "libsrb_audio.dylib" if sys.platform == "darwin" else "libsrb_audio.so"
    for path in (root / name, root / "native_audio" / name):
        try:
            lib = ctypes.CDLL(str(path))
            for fn, (res, args) in _SIG.items():
                f = getattr(lib, fn)
                f.restype, f.argtypes = res, args
            if lib.srb_rm_abi() != 1:
                continue
            return lib
        except (OSError, AttributeError):
            continue
    return None


class NativeRemoteMix:
    """Un paso nativo por bloque para el tramo remoto del bucle de mezcla."""

    MAX_DEST = 64

    @classmethod
    def open(cls, block, rate):
        lib = _load()
        if lib is None:
            return None
        try:
            return cls(lib, block, rate)
        except Exception:
            return None

    def __init__(self, lib, block, rate):
        self._l, self.block, self.rate = lib, block, rate
        self._h = lib.srb_rm_create(block, self.MAX_DEST)
        if not self._h:
            raise RuntimeError("no se pudo crear la mezcla remota nativa")
        self._table = {}
        self._route_acc = [np.zeros((block, 2), dtype=np.float32) for _ in range(self.MAX_DEST)]
        self._route_ptr = (_F * self.MAX_DEST)(*[a.ctypes.data_as(_F) for a in self._route_acc])
        self._mon_acc = [np.zeros((block, 2), dtype=np.float32) for _ in range(self.MAX_DEST)]
        self._mon_ptr = (_F * self.MAX_DEST)(*[a.ctypes.data_as(_F) for a in self._mon_acc])
        self._cfg = (_Cfg * RECEIVER_COUNT)()
        self._blocks = (_F * RECEIVER_COUNT)()
        self._masks = (_U64 * RECEIVER_COUNT)()

    def close(self):
        h, self._h = self._h, None
        if h:
            self._l.srb_rm_destroy(h)

    def _dest(self, name):
        idx = self._table.get(name)
        if idx is None:
            if len(self._table) >= self.MAX_DEST:
                raise ValueError("demasiados destinos remotos")
            idx = len(self._table)
            self._table[name] = idx
        return idx

    def route_and_monitor(self, remote_blocks, prefade_blocks, receivers, automatic_destinations,
                          toks_gain, transitions, now, slot_order, event_active, rate, blocked_monitors=()):
        """Devuelve (remote_outputs, monitor_remote_outputs) como el bucle Python."""
        auto_mask = 0
        for name in automatic_destinations:
            auto_mask |= 1 << self._dest(name)
        for i in range(RECEIVER_COUNT):
            rc = receivers[i]
            monitor_mask = 0
            for name in rc.monitor_destinations:
                if name not in blocked_monitors:
                    monitor_mask |= 1 << self._dest(name)
            envelope = transitions.get(i)
            self._cfg[i] = _Cfg(
                int(bool(rc.enabled)), int(bool(rc.muted)), int(bool(rc.automatic_active)),
                float(rc.volume), monitor_mask,
                int(envelope is not None),
                max(0.0, now - envelope[0]) if envelope else 0.0,
                float(envelope[1]) if envelope else 0.0,
                int(bool(envelope[2])) if envelope else 0)
            block = remote_blocks.get(f"remote:{i+1}")
            self._blocks[i] = block.ctypes.data_as(_F) if block is not None else _F()
        ndest = len(self._table)
        for a in self._route_acc[:ndest]:
            a.fill(0)
        for a in self._mon_acc[:ndest]:
            a.fill(0)
        L, h = self._l, self._h
        prefade = (_F * RECEIVER_COUNT)()
        for i in range(RECEIVER_COUNT):
            block = prefade_blocks.get(f"remote:{i+1}")
            prefade[i] = block.ctypes.data_as(_F) if block is not None else _F()
        headphones = sum(1 << self._table[name] for name in REMOTE_LISTEN_OUTPUTS if name in self._table)
        prefer_monitor = (_U64 * RECEIVER_COUNT)()
        for i in slot_order:
            if bool(prefade[i]) and self._cfg[i].enabled:
                prefer_monitor[i] = self._cfg[i].monitor_mask & headphones
        L.srb_rm_route_monitor_priority(h, self._cfg, RECEIVER_COUNT, self._blocks, auto_mask,
                                        float(toks_gain), float(rate), self._masks, self._route_ptr,
                                        ndest, prefer_monitor)
        slots = (ctypes.c_int * max(1, len(slot_order)))(*slot_order) if slot_order else None
        L.srb_rm_monitor(h, self._cfg, prefade, slots, len(slot_order), self._masks,
                         int(bool(event_active)), self._mon_ptr, ndest)
        # remote_outputs: destinos enrutados; monitor: destinos de monitor de las ranuras.
        remote_outputs = {}
        for i in range(RECEIVER_COUNT):
            m = self._masks[i]
            while m:
                bit = m & (-m)
                d = bit.bit_length() - 1
                m ^= bit
                for name, idx in self._table.items():
                    if idx == d and name not in remote_outputs:
                        remote_outputs[name] = self._route_acc[d].copy()
                        break
        monitor_outputs = {}
        inv = {idx: name for name, idx in self._table.items()}
        for i in slot_order:
            rc = receivers[i]
            if prefade_blocks.get(f"remote:{i+1}") is None or not rc.enabled:
                continue
            for name in rc.monitor_destinations:
                d = self._table.get(name)
                if d is None or name in blocked_monitors:
                    continue
                if inv[d] not in monitor_outputs:
                    monitor_outputs[inv[d]] = self._mon_acc[d].copy()
        return remote_outputs, monitor_outputs

    def server(self, server_sources, router):
        """Mezcla del servidor con la misma selección que mix_for_server. None si apagado."""
        with router._lock:
            if not router.server_enabled:
                return np.zeros((self.block, 2), dtype=np.float32)
            selected = set(router.send_sources)
            for i, receiver in enumerate(router.receivers, 1):
                if not receiver.enabled or receiver.muted:
                    selected.discard(f"remote:{i}")
        keys = [k for k in server_sources if k in selected]
        n = len(keys)
        out = np.zeros((self.block, 2), dtype=np.float32)
        if not n:
            self._l.srb_rm_server(out.ctypes.data_as(_F), None, None, None, 0, self.block)
            return out
        barr = (_F * n)()
        refs = []
        for j, k in enumerate(keys):
            block = np.ascontiguousarray(server_sources[k], dtype=np.float32)
            if block.shape != (self.block, 2):
                raise ValueError(f"Formato PCM incompatible: {k}")
            refs.append(block)
            barr[j] = block.ctypes.data_as(_F)
        self._l.srb_rm_server(out.ctypes.data_as(_F), barr, None, None, n, self.block)
        return out
