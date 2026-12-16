"""Composicion nativa (C++) del tramo final del ciclo: mezcla maestra, grabacion y
codificadores. Python es la reserva: si algo falla, el llamador usa el bucle de siempre.
Los VST siguen en Python y entran como ganchos por destino."""
import ctypes
import os
import sys
from pathlib import Path
import numpy as np

_F = ctypes.POINTER(ctypes.c_float)
_SZ = ctypes.c_size_t
_D = ctypes.c_double
_I = ctypes.c_int
_HOOK = ctypes.CFUNCTYPE(None, ctypes.c_void_p, _F, _SZ)

_SIG = {
    "srb_eng_abi": (_I, []),
    "srb_eng_create": (ctypes.c_void_p, [_SZ]),
    "srb_eng_destroy": (None, [ctypes.c_void_p]),
    "srb_eng_add_source": (_I, [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint]),
    "srb_eng_add_dest": (_I, [ctypes.c_void_p, ctypes.c_char_p, _I, _D, _I, _I, _I, _I, _I]),
    "srb_eng_set_route": (None, [ctypes.c_void_p, _I, _I, _I]),
    "srb_eng_begin": (None, [ctypes.c_void_p, _I, _I, _I, _I, _I, _D, _D, _D, _F, _D]),
    "srb_eng_put": (None, [ctypes.c_void_p, _I, _I, _F]),
    "srb_eng_put_remote": (None, [ctypes.c_void_p, _I, _F]),
    "srb_eng_put_monitor": (None, [ctypes.c_void_p, _I, _F]),
    "srb_eng_set_hook": (None, [ctypes.c_void_p, _I, _HOOK, ctypes.c_void_p]),
    "srb_eng_set_post_hook": (None, [ctypes.c_void_p, _I, _HOOK, ctypes.c_void_p]),
    "srb_eng_finalize": (None, [ctypes.c_void_p, _I, _I]),
    "srb_eng_pull": (_I, [ctypes.c_void_p, _I, _F, _SZ]),
}

_LOCAL_PROGRAMME = ("deck_1_Principal", "deck_5_Principal B", "deck_2_Sintonías")
F_LOCAL, F_DUCK, F_TOKS_M, F_TOKS_I, F_RELAY, F_PREVIEW, F_REPLACED, F_HW = (1 << i for i in range(8))
_KIND = {"master": 1, "recording": 2, "encoder": 3}


def _load():
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    name = "srb_audio.dll" if sys.platform == "win32" else "libsrb_audio.dylib" if sys.platform == "darwin" else "libsrb_audio.so"
    for path in (root / name, root / "native_audio" / name):
        try:
            lib = ctypes.CDLL(str(path))
            for fn, (res, args) in _SIG.items():
                f = getattr(lib, fn)
                f.restype, f.argtypes = res, args
            if lib.srb_eng_abi() != 1:
                continue
            return lib
        except (OSError, AttributeError):
            continue
    return None


class NativeEngine:
    """Un ciclo nativo por bloque para maestra, grabacion y codificadores."""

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
        self._hook_failed = False
        self._cbs = []  # mantiene vivos los CFUNCTYPE durante el ciclo

    @staticmethod
    def _flags(sid, duck_sources, toks_music, toks_intro):
        f = 0
        if sid in _LOCAL_PROGRAMME:
            f |= F_LOCAL | F_REPLACED
        if sid == "relay":
            f |= F_RELAY | F_REPLACED
        if sid == "preview" or sid.startswith("monitor_fx:"):
            f |= F_PREVIEW
        if sid in duck_sources:
            f |= F_DUCK
        if sid in toks_music:
            f |= F_TOKS_M
        if sid == toks_intro:
            f |= F_TOKS_I
        if sid.startswith(("mic_", "line_", "monitor_fx:")):
            f |= F_HW
        return f

    def _make_hook(self, fn):
        def tramp(user, data, frames):
            try:
                view = np.ctypeslib.as_array(data, shape=(int(frames), 2))
                out = fn(view.copy())
                out = np.require(out, dtype=np.float32, requirements=["C"])
                if out.shape != view.shape:
                    raise ValueError("VST devolvió una forma distinta")
                view[:] = out
            except Exception:
                self._hook_failed = True
                try:
                    np.ctypeslib.as_array(data, shape=(int(frames) * 2,))[:] = 0
                except Exception:
                    pass
        cb = _HOOK(tramp)
        self._cbs.append(cb)
        return cb

    def cycle(self, wet, dry, encoder_routes, *, duck_sources, toks_music_sources, toks_intro_source,
              tok_active, event_active, event_source, pisador_duck, previous_gain, toks_gain, duck_gain,
              remote_outputs, monitor_remote_outputs, record_active, record_hook, master_hook,
              encoders, outputs=(), variants=None, mic_open=False, record_processed=True,
              encoder_post_hooks=None):
        """Devuelve {"master": arr, "dry": arr|None, "recording": arr|None, "encoder:<id>": arr,
        "<salida>": arr}. encoders: (nombre, processed, mode 0=A/1=B, hook).
        outputs: (nombre, volumen 0..1, mute_on_mic, preview, variant_mode, device_minus2, rutas, hook);
        variant_mode: 0=wet, 1=dry, 2=wet+delay, 3=wet+reverb, 4=wet+none. variants: dict con las
        capas "delay", "reverb" y "none". Una salida -2 sin monitor no aparece en el resultado."""
        self._hook_failed = False
        self._cbs = []
        eng = self._l.srb_eng_create(self.block)
        if not eng:
            raise RuntimeError("no se pudo crear el motor nativo")
        try:
            sids = list(wet) + [sid for sid in dry if sid not in wet]
            slots = {}
            for sid in sids:
                slots[sid] = self._l.srb_eng_add_source(eng, sid.encode("utf-8"),
                    self._flags(sid, duck_sources, toks_music_sources, toks_intro_source))
            dests = {}
            want_dry = any(not processed for _, processed, _, _ in encoders)

            def add_dest(name, kind, variant, routes):
                d = self._l.srb_eng_add_dest(eng, name.encode("utf-8"), kind, 1.0, 0, 0,
                                             variant, 0, 1 if routes is None else 0)
                if routes is not None:
                    for sid, allowed in routes.items():
                        if sid in slots:
                            self._l.srb_eng_set_route(eng, d, slots[sid], 1 if allowed else 0)
                dests[name] = d
                return d

            add_dest("master", _KIND["master"], 0, encoder_routes)
            if want_dry:
                add_dest("dry_mix", _KIND["master"], 1, encoder_routes)
            if record_active:
                add_dest("recording", _KIND["recording"], 0 if record_processed else 1, None)
            for name, processed, _, _ in encoders:
                add_dest(name, _KIND["encoder"], 0 if processed else 1, encoder_routes)
            out_names = []
            for name, volume, mute, preview, variant_mode, minus2, routes, hook in outputs:
                d = self._l.srb_eng_add_dest(eng, name.encode("utf-8"), 0, float(volume), int(bool(mute)),
                                             int(bool(preview)), int(variant_mode), int(bool(minus2)),
                                             1 if routes is None else 0)
                if routes is not None:
                    for sid, allowed in routes.items():
                        if sid in slots:
                            self._l.srb_eng_set_route(eng, d, slots[sid], 1 if allowed else 0)
                dests[name] = d
                out_names.append((name, hook))

            duck_env = None
            duck_scalar = 1.0
            if isinstance(duck_gain, np.ndarray):
                env = np.require(duck_gain, dtype=np.float32, requirements=["C", "A"]).reshape(-1)
                if len(env) != self.block:
                    raise ValueError("envolvente de ducking con longitud distinta")
                duck_env = env.ctypes.data_as(_F)
                self._duck_env_ref = env
            else:
                duck_scalar = float(duck_gain)
            self._l.srb_eng_begin(eng, int(bool(tok_active)), int(bool(event_active)),
                                  int(bool(remote_outputs)), int(bool(mic_open)), slots.get(event_source, -1),
                                  float(pisador_duck), float(previous_gain), float(toks_gain),
                                  duck_env, duck_scalar)
            layers = [(0, wet), (1, dry)]
            if variants:
                layers += [(2, variants.get("delay") or {}), (3, variants.get("reverb") or {}),
                           (4, variants.get("none") or {})]
            for layer, store in layers:
                for sid, block in store.items():
                    if sid not in slots:
                        slots[sid] = self._l.srb_eng_add_source(eng, sid.encode("utf-8"),
                            self._flags(sid, duck_sources, toks_music_sources, toks_intro_source))
                    data = np.require(block, dtype=np.float32, requirements=["C", "A"])
                    if data.shape != (self.block, 2):
                        raise ValueError("bloque con forma distinta")
                    self._l.srb_eng_put(eng, slots[sid], layer, data.ctypes.data_as(_F))
            for name, d in dests.items():
                remote = remote_outputs.get(name)
                if remote is not None:
                    self._l.srb_eng_put_remote(eng, d, np.require(remote, dtype=np.float32,
                        requirements=["C", "A"]).ctypes.data_as(_F))
                monitor = monitor_remote_outputs.get(name)
                if monitor is not None:
                    self._l.srb_eng_put_monitor(eng, d, np.require(monitor, dtype=np.float32,
                        requirements=["C", "A"]).ctypes.data_as(_F))
            if master_hook is not None:
                self._l.srb_eng_set_hook(eng, dests["master"], self._make_hook(master_hook), None)
            if record_active and record_hook is not None:
                self._l.srb_eng_set_hook(eng, dests["recording"], self._make_hook(record_hook), None)
            for name, _, mode, hook in encoders:
                if hook is not None:
                    self._l.srb_eng_set_hook(eng, dests[name], self._make_hook(hook), None)
            for name, hook in (encoder_post_hooks or {}).items():
                self._l.srb_eng_set_post_hook(eng, dests[name], self._make_hook(hook), None)
            for name, hook in out_names:
                if hook is not None:
                    self._l.srb_eng_set_hook(eng, dests[name], self._make_hook(hook), None)
            self._l.srb_eng_finalize(eng, dests["master"], 0)
            if want_dry:
                self._l.srb_eng_finalize(eng, dests["dry_mix"], 0)
            if record_active:
                self._l.srb_eng_finalize(eng, dests["recording"], 0)
            for name, _, mode, _ in encoders:
                self._l.srb_eng_finalize(eng, dests[name], mode)
            for name, _ in out_names:
                self._l.srb_eng_finalize(eng, dests[name], 0)

            out = {}
            scratch = np.empty((self.block, 2), dtype=np.float32)
            names = ["master"] + (["dry_mix"] if want_dry else []) \
                + (["recording"] if record_active else []) + [n for n, _, _, _ in encoders]
            for name in names:
                if not self._l.srb_eng_pull(eng, dests[name], scratch.ctypes.data_as(_F), self.block):
                    raise RuntimeError(f"destino sin bloque: {name}")
                out[name] = scratch.copy()
            for name, _ in out_names:
                if self._l.srb_eng_pull(eng, dests[name], scratch.ctypes.data_as(_F), self.block):
                    out[name] = scratch.copy()  # una salida -2 sin monitor queda fuera, como en el bucle
            if self._hook_failed:
                raise RuntimeError("un gancho VST falló durante el ciclo nativo")
            return out
        finally:
            self._l.srb_eng_destroy(eng)
