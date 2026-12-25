import ctypes, os, sys, unittest
import numpy as np

_NAME = "srb_audio.dll" if sys.platform == "win32" else "libsrb_audio.dylib" if sys.platform == "darwin" else "libsrb_audio.so"
LIB = ctypes.CDLL(os.path.join(os.path.dirname(__file__), "..", _NAME))
FRAMES = 512
P = ctypes.POINTER(ctypes.c_float)
HOOK = ctypes.CFUNCTYPE(None, ctypes.c_void_p, P, ctypes.c_size_t)

LIB.srb_eng_create.argtypes = [ctypes.c_size_t]
LIB.srb_eng_create.restype = ctypes.c_void_p
LIB.srb_eng_destroy.argtypes = [ctypes.c_void_p]
LIB.srb_eng_add_source.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint]
LIB.srb_eng_add_dest.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int, ctypes.c_double,
                                 ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int]
LIB.srb_eng_set_route.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int]
LIB.srb_eng_begin.argtypes = [ctypes.c_void_p] + [ctypes.c_int] * 5 + [ctypes.c_double] * 3 + [P, ctypes.c_double]
LIB.srb_eng_put.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, P]
LIB.srb_eng_put_remote.argtypes = [ctypes.c_void_p, ctypes.c_int, P]
LIB.srb_eng_put_monitor.argtypes = [ctypes.c_void_p, ctypes.c_int, P]
LIB.srb_eng_set_hook.argtypes = [ctypes.c_void_p, ctypes.c_int, HOOK, ctypes.c_void_p]
LIB.srb_eng_finalize.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
LIB.srb_eng_pull.argtypes = [ctypes.c_void_p, ctypes.c_int, P, ctypes.c_size_t]
LIB.srb_eng_pull.restype = ctypes.c_int

LOCAL_PROG = ("deck_1_Principal", "deck_5_Principal B", "deck_2_Sintonías")
REPLACED = ("relay",) + LOCAL_PROG
F_LOCAL, F_DUCK, F_TOKS_M, F_TOKS_I, F_RELAY, F_PREVIEW, F_REPLACED, F_HW = (1 << i for i in range(8))


def flags_for(sid, duck_sources, toks_music, toks_intro):
    f = 0
    if sid in LOCAL_PROG: f |= F_LOCAL | F_REPLACED
    if sid == "relay": f |= F_RELAY | F_REPLACED
    if sid == "preview": f |= F_PREVIEW
    if sid in duck_sources: f |= F_DUCK
    if sid in toks_music: f |= F_TOKS_M
    if sid == toks_intro: f |= F_TOKS_I
    if sid.startswith(("mic_", "line_")): f |= F_HW
    return f


class Ref:
    """Composicion del ciclo en NumPy puro, espejo independiente del bucle."""

    def __init__(self, sids, duck_sources, toks_music, toks_intro, *, independent_cart=False):
        self.sids = sids
        self.local = ("deck_1_Principal", "deck_5_Principal B") if independent_cart else LOCAL_PROG
        self.replaced = ("relay",) + self.local
        self.duck_sources = duck_sources
        self.toks_music = toks_music
        self.toks_intro = toks_intro
        self.prev_pad = None  # como pad_from_valid del motor: sin valor previo no hay rampa

    def gains(self, pisador, previous, toks, duck):
        out = {}
        prev_pad = self.prev_pad
        self.prev_pad = pisador
        ramp_ok = prev_pad is not None
        for sid in self.sids:
            pad = pisador if sid in self.local else 1.0
            prev = previous if sid in self.local or sid == "relay" else 1.0
            tok = toks if sid in self.toks_music or sid == self.toks_intro or sid == "relay" else 1.0
            d = duck if sid in self.duck_sources else 1.0
            if sid in self.local and ramp_ok and prev_pad != pisador:
                ramp = np.linspace(prev_pad, pisador, FRAMES)
                out[sid] = ramp * np.asarray(prev * tok * d).reshape(FRAMES) if np.ndim(d) else ramp * prev * tok * d
            else:
                out[sid] = pad * prev * tok * d
        return out

    def select(self, order, allowed, tok_active, preview, remote_here, event_sid):
        return [sid for sid in order
                if allowed(sid)
                and (not tok_active or sid != "relay")
                and (preview or sid != "preview")
                and (not remote_here or sid not in self.replaced or sid == event_sid)]

    def base(self, view, routes, gains, tok_active, preview, remote_here, event_sid):
        mix = np.zeros((FRAMES, 2))
        allowed = (lambda sid: True) if routes is None else (
            lambda sid: routes.get(sid, not sid.startswith(("mic_", "line_"))))
        for sid in self.select(list(view), allowed, tok_active, preview, remote_here, event_sid):
            mix = mix + view[sid] * np.asarray(gains[sid]).reshape(FRAMES, 1) if np.ndim(gains[sid]) else mix + view[sid] * gains[sid]
        return mix


def clip(x, gain=1.0):
    return np.clip(x * gain, -1.0, 1.0)


class EngineParity(unittest.TestCase):
    def test_random_cycles(self):
        rng = np.random.default_rng(2026)
        pool = ["deck_1_Principal", "deck_5_Principal B", "deck_2_Sintonías", "deck_3_Auxiliar",
                "mic_1", "mic_2", "line_1", "line_3", "relay", "preview", "hora", "tocks"]
        for case in range(25):
            sids = [s for s in pool if rng.random() < .8]
            if not sids:
                continue
            duck_sources = {s for s in sids if rng.random() < .4}
            toks_music = {s for s in sids if rng.random() < .4}
            toks_intro = rng.choice(sids) if rng.random() < .5 else None
            ref = Ref(sids, duck_sources, toks_music, toks_intro)
            eng = LIB.srb_eng_create(FRAMES)
            self.assertTrue(eng)
            try:
                slots = {sid: LIB.srb_eng_add_source(eng, sid.encode(), flags_for(sid, duck_sources, toks_music, toks_intro)) for sid in sids}
                # Destinos: 2 fisicas, maestro, grabacion, 2 encoders, una fisica solo-monitor (-2)
                dspecs = [
                    ("principal", 0, 1), ("monitor", 0, 1), ("passthrough", 0, 1),
                    ("master", 1, 1), ("recording", 2, 1), ("encoder:1", 3, 1), ("encoder:2", 3, 1),
                ]
                vol = {d[0]: float(rng.uniform(0, 1)) for d in dspecs}
                mute_on_mic = {d[0]: bool(rng.random() < .5) for d in dspecs}
                preview_out = {"monitor": 1}
                minus2 = {"passthrough"}
                variant = {d[0]: int(rng.integers(0, 4)) if d[1] == 0 else (1 if d[0] == "encoder:2" else 0) for d in dspecs}
                dslots = {}
                for name, kind, _ in dspecs:
                    routes_null = 1 if name in ("recording",) else 0
                    dslots[name] = LIB.srb_eng_add_dest(eng, name.encode(), kind, vol[name],
                                                        int(mute_on_mic[name]), preview_out.get(name, 0),
                                                        variant[name], int(name in minus2), routes_null)
                routes = {}
                for name, kind, _ in dspecs:
                    r = {}
                    for sid in sids:
                        if rng.random() < .7:
                            r[sid] = bool(rng.random() < .7)
                            LIB.srb_eng_set_route(eng, dslots[name], slots[sid], int(r[sid]))
                    routes[name] = r

                for cycle in range(6):
                    wet, dry, var_d, var_r = {}, {}, {}, {}
                    for sid in sids:
                        if rng.random() < .85:
                            wet[sid] = rng.standard_normal((FRAMES, 2)).astype(np.float32) * .3
                        if rng.random() < .85:
                            dry[sid] = rng.standard_normal((FRAMES, 2)).astype(np.float32) * .3
                        if rng.random() < .6:
                            var_d[sid] = rng.standard_normal((FRAMES, 2)).astype(np.float32) * .3
                        if rng.random() < .6:
                            var_r[sid] = rng.standard_normal((FRAMES, 2)).astype(np.float32) * .3
                    remote_out = {n: rng.standard_normal((FRAMES, 2)).astype(np.float32) * .2
                                  for n, _, _ in dspecs if rng.random() < .5}
                    monitor_out = {n: rng.standard_normal((FRAMES, 2)).astype(np.float32) * .2
                                   for n, _, _ in dspecs if rng.random() < .5}
                    tok_active = bool(rng.random() < .3)
                    event_sid = rng.choice(sids) if rng.random() < .4 else None
                    event_active = bool(rng.random() < .3)
                    mic_open = bool(rng.random() < .3)
                    pisador, previous, toks = (float(rng.uniform(.2, 1)) for _ in range(3))
                    use_env = bool(rng.random() < .5)
                    duck = (rng.uniform(0, 1, (FRAMES, 1)).astype(np.float32)
                            if use_env else float(rng.uniform(.2, 1)))

                    gains = ref.gains(pisador, previous, toks, duck)
                    views = {0: wet, 1: dry,
                             2: {**wet, **var_d}, 3: {**wet, **var_r}}
                    exp = {}
                    for name, kind, _ in dspecs:
                        remote_here = name in remote_out if kind != 1 else bool(remote_out)
                        r = None if name == "recording" else routes[name]
                        if name in minus2:
                            # Solo-monitor: el volumen general ya no atenua el
                            # monitor remoto; solo recorte final.
                            exp[name] = clip(monitor_out[name].astype(np.float64), 1.0) if name in monitor_out else None
                            continue
                        base = ref.base(views[variant[name]], r, gains, tok_active,
                                        bool(preview_out.get(name, 0)), remote_here, event_sid)
                        if kind in (0, 2, 3):
                            if name in remote_out and not event_active:
                                base = base + remote_out[name]
                        g = (0.0 if (mic_open and mute_on_mic[name]) else vol[name]) if kind == 0 else 1.0
                        exp[name] = clip(base, g)
                        # El monitor remoto se suma despues del volumen general
                        # (lo gobierna el volumen propio del receptor); con micro
                        # abierto y silenciar-con-micro queda cerrado.
                        if kind in (0, 2, 3) and name in monitor_out:
                            if not (kind == 0 and mic_open and mute_on_mic[name]):
                                exp[name] = clip(exp[name] + monitor_out[name], 1.0)

                    LIB.srb_eng_begin(eng, int(tok_active), int(event_active), int(bool(remote_out)),
                                      int(mic_open), slots.get(event_sid, -1), pisador, previous, toks,
                                      duck.ctypes.data_as(P) if use_env else None,
                                      1.0 if use_env else duck)
                    for layer, store in ((0, wet), (1, dry), (2, var_d), (3, var_r)):
                        for sid, block in store.items():
                            LIB.srb_eng_put(eng, slots[sid], layer, block.ctypes.data_as(P))
                    for name, _, _ in dspecs:
                        if name in remote_out:
                            LIB.srb_eng_put_remote(eng, dslots[name], remote_out[name].ctypes.data_as(P))
                        if name in monitor_out:
                            LIB.srb_eng_put_monitor(eng, dslots[name], monitor_out[name].ctypes.data_as(P))
                        LIB.srb_eng_finalize(eng, dslots[name], 0)
                    out = np.empty((FRAMES, 2), dtype=np.float32)
                    for name, _, _ in dspecs:
                        got = LIB.srb_eng_pull(eng, dslots[name], out.ctypes.data_as(P), FRAMES)
                        if exp[name] is None:
                            self.assertEqual(got, 0, f"{case}/{cycle}/{name}: esperaba ausencia")
                        else:
                            self.assertEqual(got, 1, f"{case}/{cycle}/{name}: falta bloque")
                            np.testing.assert_allclose(out, exp[name], atol=1e-5,
                                                       err_msg=f"{case}/{cycle}/{name}")
            finally:
                LIB.srb_eng_destroy(eng)

    def test_hook_positions(self):
        # Modo A (cadena propia): remoto antes del gancho. Modo B (maestra): gancho antes del remoto.
        eng = LIB.srb_eng_create(FRAMES)
        self.assertTrue(eng)
        try:
            s = LIB.srb_eng_add_source(eng, b"deck_3_Auxiliar", 0)
            da = LIB.srb_eng_add_dest(eng, b"encoder:1", 3, 1.0, 0, 0, 0, 0, 1)
            db = LIB.srb_eng_add_dest(eng, b"encoder:2", 3, 1.0, 0, 0, 0, 0, 1)
            base = np.full((FRAMES, 2), 0.5, dtype=np.float32)
            remote = np.full((FRAMES, 2), 0.25, dtype=np.float32)

            def hook(user, block, frames):
                ctypes.cast(block, P)  # in situ: x -> x*0.5 + 0.125
                arr = np.ctypeslib.as_array(block, shape=(int(frames) * 2,))
                arr[:] = arr * 0.5 + 0.125

            cb = HOOK(hook)
            LIB.srb_eng_begin(eng, 0, 0, 1, 0, -1, 1.0, 1.0, 1.0, None, 1.0)
            LIB.srb_eng_put(eng, s, 0, base.ctypes.data_as(P))
            LIB.srb_eng_put_remote(eng, da, remote.ctypes.data_as(P))
            LIB.srb_eng_put_remote(eng, db, remote.ctypes.data_as(P))
            LIB.srb_eng_set_hook(eng, da, cb, None)
            LIB.srb_eng_set_hook(eng, db, cb, None)
            LIB.srb_eng_finalize(eng, da, 0)  # modo A: (0.5+0.25)*0.5+0.125 = 0.5
            LIB.srb_eng_finalize(eng, db, 1)  # modo B: (0.5*0.5+0.125)+0.25 = 0.625
            out = np.empty((FRAMES, 2), dtype=np.float32)
            LIB.srb_eng_pull(eng, da, out.ctypes.data_as(P), FRAMES)
            np.testing.assert_allclose(out, 0.5, atol=1e-6, err_msg="modo A")
            LIB.srb_eng_pull(eng, db, out.ctypes.data_as(P), FRAMES)
            np.testing.assert_allclose(out, 0.625, atol=1e-6, err_msg="modo B")
        finally:
            LIB.srb_eng_destroy(eng)


if __name__ == "__main__":
    unittest.main()
