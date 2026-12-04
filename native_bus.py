"""Bus de programa nativo (C++). Python sigue siendo el reserva: si algo falla, se devuelve None y se mezcla como siempre."""
import ctypes
import os
import sys
import time
from pathlib import Path
import numpy as np

_F = ctypes.POINTER(ctypes.c_float)
_SZ = ctypes.c_size_t
_D = ctypes.c_double
_I = ctypes.c_int
LAYER = {"wet": 0, "dry": 1, "delay": 2, "reverb": 3}
VARIANT = {"none": 0, "delay": 1, "reverb": 2}
_SIG = {
    "srb_bus_abi": (_I, []),
    "srb_bus_create": (ctypes.c_void_p, [_SZ, _I, _SZ]),
    "srb_bus_destroy": (None, [ctypes.c_void_p]),
    "srb_bus_step": (None, [ctypes.c_void_p]),
    "srb_bus_submit_layer": (None, [ctypes.c_void_p, _I, ctypes.c_char_p, _F, _SZ]),
    "srb_bus_clear_source": (None, [ctypes.c_void_p, ctypes.c_char_p]),
    "srb_bus_set_exclusive_hourly": (None, [ctypes.c_void_p, _I]),
    "srb_bus_set_pisador": (None, [ctypes.c_void_p, _I, ctypes.c_float]),
    "srb_bus_set_fade": (None, [ctypes.c_void_p, _I, _D, _D]),
    "srb_bus_set_ducking": (None, [ctypes.c_void_p, _I, _D, _D, _D, _I, _D, _D, _D, _D, _D]),
    "srb_bus_set_voice_source": (None, [ctypes.c_void_p, ctypes.c_char_p, _I]),
    "srb_bus_set_source_flags": (None, [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint]),
    "srb_bus_set_output": (None, [ctypes.c_void_p, _SZ, ctypes.c_float, _I]),
    "srb_bus_set_output_mode": (None, [ctypes.c_void_p, _SZ, _I, _I, _I]),
    "srb_bus_set_route": (None, [ctypes.c_void_p, _SZ, ctypes.c_char_p, _I, _I]),
    "srb_bus_pull": (_I, [ctypes.c_void_p, _SZ, _F, _SZ]),
}
BUS_EVENT = 8
BUS_USES_TOKS = 128


def _load():
    if os.environ.get("SRB_NATIVE_AUDIO", "1") == "0" or os.environ.get("SRB_NATIVE_BUS", "1") == "0":
        return None
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    name = "srb_audio.dll" if sys.platform == "win32" else "libsrb_audio.dylib" if sys.platform == "darwin" else "libsrb_audio.so"
    for path in (root / name, root / "native_audio" / name):
        try:
            lib = ctypes.CDLL(str(path))
            for fn, (res, args) in _SIG.items():
                f = getattr(lib, fn)
                f.restype, f.argtypes = res, args
            if lib.srb_bus_abi() != 1:
                continue
            return lib
        except (OSError, AttributeError):
            continue
    return None


class NativeBus:
    """Un bus nativo avanzado por el reloj de Python (un paso por bloque, 1:1)."""

    @classmethod
    def open(cls, block, rate, output_names):
        lib = _load()
        if lib is None:
            return None
        try:
            return cls(lib, block, rate, list(output_names))
        except Exception:
            return None

    def __init__(self, lib, block, rate, names):
        self._l, self.block, self.names = lib, block, names
        self.index = {n: i for i, n in enumerate(names)}
        self._h = lib.srb_bus_create(block, rate, len(names))
        if not self._h:
            raise RuntimeError("no se pudo crear el bus nativo")
        self._buf = np.empty((block, 2), dtype=np.float32)
        self._known_routes = {}
        self._flagged = {}
        self.failed = False

    def close(self):
        h, self._h = self._h, None
        if h:
            self._l.srb_bus_destroy(h)

    def submit(self, layer, sid, block):
        if not self._h or block is None or not len(block):
            return
        a = np.ascontiguousarray(block, dtype=np.float32)
        self._l.srb_bus_submit_layer(self._h, LAYER[layer], sid.encode(), a.ctypes.data_as(_F), len(a))

    def clear_source(self, sid):
        if self._h:
            self._l.srb_bus_clear_source(self._h, sid.encode())

    def step(self):
        if self._h:
            self._l.srb_bus_step(self._h)

    def pull(self, name):
        """Bloque ya mezclado (copia propia) o None si no hay."""
        if not self._h or name not in self.index:
            return None
        out = np.empty((self.block, 2), dtype=np.float32)
        if self._l.srb_bus_pull(self._h, self.index[name], out.ctypes.data_as(_F), self.block):
            return out
        return None

    def sync(self, cfg, st, now=None):
        """Copia al bus nativo el estado que Python usaba por bloque. `cfg` = audio_config, `st` = el bus de Python."""
        if not self._h:
            return
        L, h = self._l, self._h
        now = time.monotonic() if now is None else now
        tok = getattr(st, "hourly_tok_exclusive", None)
        L.srb_bus_set_exclusive_hourly(h, int(bool(tok and tok[0].is_playing and tok[0]._play_token == tok[1])))
        active = st.pisador_source
        L.srb_bus_set_pisador(h, int(bool(active and active.is_playing)), float(st.pisador_gain))
        L.srb_bus_set_fade(h, 0, max(0.0, (st.toks_fade_deadline or 0.0) - now) if st.toks_fade_deadline else 0.0, float(st.toks_fade_duration))
        prev = getattr(st, "remote_previous_transition", None)
        L.srb_bus_set_fade(h, 1, max(0.0, prev[0] - now) if prev else 0.0, float(prev[1]) if prev else 1.0)
        ev = getattr(st, "scheduled_event_deck", None)
        event_sid = ev[0].source_id if ev and ev[0].is_playing and ev[0]._play_token == ev[1] else None
        flags = {}
        for sid in (*getattr(st, "toks_music_sources", ()), getattr(st, "toks_intro_source", None)):
            if sid:
                flags[sid] = flags.get(sid, 0) | BUS_USES_TOKS
        if event_sid:
            flags[event_sid] = flags.get(event_sid, 0) | BUS_EVENT
        for sid in set(self._flagged) | set(flags):
            if self._flagged.get(sid) != flags.get(sid, 0):
                L.srb_bus_set_source_flags(h, sid.encode(), flags.get(sid, 0))
        self._flagged = flags
        L.srb_bus_set_ducking(
            h, int(bool(cfg.ducking_voice_enabled)), 10.0 ** (cfg.ducking_voice_threshold_db / 20.0), float(cfg.ducking_voice_hold_ms),
            cfg.ducking_attenuation_pct / 100.0, int(bool(getattr(st, "manual_ducking", False))),
            float(cfg.ducking_manual_down_ms), float(cfg.ducking_manual_up_ms),
            cfg.ducking_voice_pct / 100.0, float(cfg.ducking_voice_down_ms), float(cfg.ducking_voice_up_ms))
        for sid in cfg.ducking_voice_sources:
            kind, index = sid.split("_")
            L.srb_bus_set_voice_source(h, sid.encode(), int(bool(getattr(cfg, f"{kind}{index}_active", False))))
        mic_open = any(getattr(cfg, f"mic{i}_active", False) for i in range(1, 9))
        for name, i in self.index.items():
            effects = cfg.output_effects[name]
            key = "both" if effects["delay"] and effects["reverb"] else "delay" if effects["delay"] else "reverb" if effects["reverb"] else "none"
            variant = 0 if key == "both" else VARIANT[key]
            mute = mic_open and cfg.mute_on_mic.get(name, False)
            L.srb_bus_set_output(h, i, 0.0 if mute else cfg.output_volumes[name] / 100.0, int(name.startswith("monitor")))
            L.srb_bus_set_output_mode(h, i, int(bool(cfg.output_processed[name])), variant, 0)
            routes = cfg.output_routes[name]
            if routes != self._known_routes.get(name):
                L.srb_bus_set_route(h, i, None, 0, 1)
                for sid, ok in routes.items():
                    L.srb_bus_set_route(h, i, sid.encode(), int(bool(ok)), 0)
                self._known_routes[name] = dict(routes)
