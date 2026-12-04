import ctypes, os, sys, unittest
import numpy as np
ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, ROOT)
import native_mixer
import remote_audio

def load():
    for p in (os.path.join(ROOT, "libsrb_audio.so"), os.path.join(ROOT, "native_audio", "libsrb_audio.so"), os.path.join(ROOT, "srb_audio.dll")):
        if os.path.exists(p):
            return ctypes.CDLL(p)
    raise unittest.SkipTest("sin biblioteca nativa")

F = ctypes.POINTER(ctypes.c_float); SZ = ctypes.c_size_t; D = ctypes.c_double; I = ctypes.c_int; V = ctypes.c_void_p

def lib():
    l = load()
    if not hasattr(l, "srb_rr_create"): raise unittest.SkipTest("sin srb_rr")
    l.srb_rr_create.restype = V
    for n, a, r in (("srb_rr_destroy", [V], None), ("srb_rr_config", [V, I, I, I, I, D, I, D, D, D, D], None),
                    ("srb_rr_reset", [V, I], None), ("srb_rr_advance_missing", [V, I, SZ, D], I),
                    ("srb_rr_detect_silence", [V, I, F, SZ, D], I), ("srb_rr_apply_fade", [V, I, F, F, SZ, D, I], None),
                    ("srb_rr_route_gain", [V, I], D), ("srb_rr_state", [V, I, ctypes.POINTER(SZ), ctypes.POINTER(I), ctypes.POINTER(D)], None)):
        f = getattr(l, n); f.argtypes = a; f.restype = r
    return l

class T(unittest.TestCase):
    def test_parity_with_python_router(self):
        l = lib(); saved = native_mixer._lib; native_mixer._lib = None   # referencia: NumPy puro
        try:
            rng = np.random.default_rng(11); B, rate = 512, 48000
            ref = remote_audio.RemoteAudioRouter(); h = l.srb_rr_create()
            for case in range(40):
                i = int(rng.integers(0, 10)); rc = ref.receivers[i]
                rc.enabled = bool(rng.random() < .85); rc.muted = bool(rng.random() < .25)
                rc.automatic_active = bool(rng.random() < .5); rc.volume = float(rng.uniform(0, 1.2))
                rc.silence_enabled = bool(rng.random() < .7); rc.silence_db = float(rng.uniform(-60, -20))
                rc.silence_seconds = float(rng.uniform(.02, .2))
                rc.fade_in = float(rng.choice([0, .01, .05])); rc.fade_out = float(rng.choice([0, .01, .05]))
                l.srb_rr_config(h, i, rc.enabled, rc.muted, rc.automatic_active, rc.volume, rc.silence_enabled,
                                rc.silence_db, rc.silence_seconds, rc.fade_in, rc.fade_out)
                if rng.random() < .3:
                    ref.set_receiver_enabled(i, rc.enabled); l.srb_rr_reset(h, i)
                for step in range(25):
                    kind = rng.random()
                    if kind < .2:
                        a = ref.advance_missing_audio(i, B, rate); b = l.srb_rr_advance_missing(h, i, B, rate)
                        self.assertEqual(bool(a), bool(b), f"missing {case}/{step}")
                    else:
                        amp = float(rng.choice([0.0, 0.0005, 0.02, 0.5]))
                        blk = (rng.standard_normal((B, 2)) * amp).astype(np.float32)
                        a = ref.detect_silence(i, blk, rate)
                        b = l.srb_rr_detect_silence(h, i, blk.ctypes.data_as(F), B, rate)
                        self.assertEqual(bool(a), bool(b), f"silence {case}/{step}")
                        audible = not a
                        outr = ref.apply_fade(i, blk, rate, audible=audible)
                        outc = np.empty_like(blk)
                        l.srb_rr_apply_fade(h, i, blk.ctypes.data_as(F), outc.ctypes.data_as(F), B, rate, int(audible))
                        self.assertLess(float(np.max(np.abs(outr - outc))), 1e-5, f"fade {case}/{step}")
                    sf, sl, fg = SZ(), I(), D()
                    l.srb_rr_state(h, i, ctypes.byref(sf), ctypes.byref(sl), ctypes.byref(fg))
                    self.assertEqual(sf.value, ref._silence_frames[i]); self.assertEqual(bool(sl.value), ref._silent[i])
                    self.assertAlmostEqual(fg.value, ref._fade_gain[i], places=5)
                    g = l.srb_rr_route_gain(h, i)
                    exp = -1.0 if (not rc.enabled or rc.muted) else max(0.0, min(1.0, rc.volume))
                    self.assertAlmostEqual(g, exp, places=9)
            l.srb_rr_destroy(h)
        finally:
            native_mixer._lib = saved

if __name__ == "__main__":
    unittest.main()
