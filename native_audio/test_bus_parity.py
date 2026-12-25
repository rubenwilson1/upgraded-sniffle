"""Banco de paridad H1: referencia Python (bus_core) frente al motor C++ (srb_bus_mix_output).
Solo prueba calculo numerico con entradas sinteticas. No prueba Windows ni audio real."""
import ctypes, os, sys, unittest
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import native_mixer
from bus_core import mix_output_reference, DUCKED, LOCAL_PROGRAMME

F = dict(relay=1, preview=2, replaced=4, event=8, allowed=16, duck=32, prev=64, toks=128, pad=256)
REPLACED = ("deck_1_Principal", "deck_5_Principal B", "deck_2_Sintonías", "relay")
CART = "deck_2_Sintonías"
PLAYLIST_SOURCES = ("deck_1_Principal", "deck_5_Principal B")

class Src(ctypes.Structure):
    _fields_ = [("samples", ctypes.POINTER(ctypes.c_float)), ("flags", ctypes.c_uint)]

class Params(ctypes.Structure):
    _fields_ = [("exclusive_hourly", ctypes.c_int), ("preview", ctypes.c_int), ("remote", ctypes.c_int),
                ("pad", ctypes.c_float), ("previous", ctypes.c_float), ("toks", ctypes.c_float),
                ("duck_scalar", ctypes.c_float), ("duck_envelope", ctypes.POINTER(ctypes.c_float)),
                ("volume", ctypes.c_float), ("clip_programme", ctypes.c_int)]

def native_output(blocks, routes, hourly, preview, remote, event_source, pad, duck, previous, toks,
                  toks_sources, toks_intro, volume, *, independent_cart=False, follow_duck=False):
    fn = native_mixer._lib.srb_bus_mix_output
    fn.argtypes = [ctypes.POINTER(ctypes.c_float), ctypes.c_size_t, ctypes.POINTER(Src), ctypes.c_size_t, ctypes.POINTER(Params)]
    fn.restype = None
    frames = len(next(iter(blocks.values())))
    keep = []
    srcs = (Src * len(blocks))()
    for entry, (sid, block) in zip(srcs, blocks.items()):
        block = np.ascontiguousarray(block, dtype=np.float32); keep.append(block)
        allowed = routes is None or routes.get(sid, not sid.startswith(("mic_", "line_")))
        flags = (F["relay"] if sid == "relay" else 0) | (F["preview"] if sid == "preview" else 0)
        flags |= F["replaced"] if sid in REPLACED else 0
        flags |= F["event"] if sid == event_source else 0
        flags |= F["allowed"] if allowed else 0
        flags |= F["duck"] if sid in DUCKED else 0
        flags |= F["pad"] | F["prev"] if sid in LOCAL_PROGRAMME else (F["prev"] if sid == "relay" else 0)
        flags |= F["toks"] if sid in toks_sources or sid == toks_intro or sid == "relay" else 0
        entry.samples = block.ctypes.data_as(ctypes.POINTER(ctypes.c_float)); entry.flags = flags
        if independent_cart and sid == CART:
            entry.flags &= ~(F["replaced"] | F["pad"] | F["prev"] | F["duck"])
            if follow_duck:
                entry.flags |= F["duck"]
    p = Params(int(hourly), int(preview), int(remote), pad, previous, toks, 1.0, None, volume, 0)
    if np.isscalar(duck):
        p.duck_scalar = duck
    else:
        d = np.ascontiguousarray(duck.reshape(-1), dtype=np.float32); keep.append(d)
        p.duck_envelope = d.ctypes.data_as(ctypes.POINTER(ctypes.c_float))
    out = np.empty((frames, 2), dtype=np.float32)
    fn(out.ctypes.data_as(ctypes.POINTER(ctypes.c_float)), frames, srcs, len(blocks), ctypes.byref(p))
    return out

class BusParity(unittest.TestCase):
    def setUp(self):
        if native_mixer._lib is None or not hasattr(native_mixer._lib, "srb_bus_mix_output"):
            self.skipTest("biblioteca nativa sin srb_bus_mix_output")

    def test_random_scenarios(self):
        rng = np.random.default_rng(7)
        ids = ["deck_1_Principal", "deck_5_Principal B", "deck_2_Sintonías", "deck_3_Auxiliar", "relay",
               "preview", "mic_1", "mic_2", "line_1", "remote_9"]
        worst = 0.0
        for case in range(300):
            frames = int(rng.choice([64, 480, 1024]))
            chosen = [s for s in ids if rng.random() < .6] or ["mic_1"]
            blocks = {s: (rng.standard_normal((frames, 2)) * .4).astype(np.float32) for s in chosen}
            routes = None if rng.random() < .3 else {s: bool(rng.random() < .7) for s in chosen if rng.random() < .8}
            duck = float(rng.uniform(.1, 1)) if rng.random() < .5 else rng.uniform(.1, 1, (frames, 1)).astype(np.float32)
            args = (routes, bool(rng.random() < .3), bool(rng.random() < .5), bool(rng.random() < .4),
                    "deck_2_Sintonías" if rng.random() < .3 else None,
                    float(rng.uniform(.2, 1)), duck, float(rng.uniform(.2, 1)), float(rng.uniform(.2, 1)),
                    frozenset(rng.choice(ids, 2)), "deck_3_Auxiliar" if rng.random() < .3 else None,
                    float(rng.uniform(0, 1.5)))
            a = mix_output_reference(blocks, *args)
            b = native_output(blocks, *args)
            err = float(np.max(np.abs(a - b)))
            worst = max(worst, err)
            self.assertLess(err, 2e-5, f"caso {case}")
        print("error maximo", worst)

    def test_against_production_helpers(self):
        """Compara con las funciones reales de produccion (programme_routes/gain, suma numpy)."""
        rng = np.random.default_rng(11)
        ids = ["deck_1_Principal", "deck_2_Sintonías", "deck_3_Auxiliar", "relay", "preview", "mic_1", "line_1"]
        toks_sources = frozenset(("deck_1_Principal",))
        for case in range(200):
            frames = 1024
            blocks = {s: (rng.standard_normal((frames, 2)) * .4).astype(np.float32) for s in ids if rng.random() < .7} or {"mic_1": np.zeros((frames, 2), np.float32)}
            routes = {s: bool(rng.random() < .8) for s in blocks}
            duck = float(rng.uniform(.2, 1)) if case % 2 else rng.uniform(.2, 1, (frames, 1)).astype(np.float32)
            pad, prev, toks, vol = (float(rng.uniform(.3, 1)) for _ in range(4))
            hourly, preview, remote = bool(rng.random() < .3), bool(rng.random() < .5), bool(rng.random() < .4)
            event = "deck_1_Principal" if rng.random() < .3 else None
            follow_duck = bool(case % 3)
            mix = np.zeros((frames, 2), dtype=np.float32)
            for sid in native_mixer.programme_routes(blocks, routes, hourly, preview, remote, event):
                local = sid in PLAYLIST_SOURCES
                ducked = follow_duck if sid == CART else sid in DUCKED
                gain = native_mixer.programme_gain(
                    pad if local else 1.0, duck if ducked else 1.0,
                    prev if local or sid == "relay" else 1.0,
                    toks if sid in toks_sources or sid == "relay" else 1.0)
                mix += blocks[sid] * gain
            expected = np.clip(mix * np.float32(vol), -1, 1)
            actual = native_output(blocks, routes, hourly, preview, remote, event, pad, duck, prev, toks, toks_sources, None, vol,
                                   independent_cart=True, follow_duck=follow_duck)
            self.assertLess(float(np.max(np.abs(expected - actual))), 2e-5, f"caso {case}")


if __name__ == "__main__":
    unittest.main()
