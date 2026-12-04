"""H2: bus C++ con hilo propio. Mezcla paso a paso frente a la referencia Python y prueba del hilo.
Solo Linux, audio sintetico. No prueba Windows ni audio real."""
import ctypes, os, sys, time, unittest
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import native_mixer
from bus_core import mix_output_reference

P = ctypes.POINTER(ctypes.c_float)
SZ = ctypes.c_size_t
EVENT, TOKS = 8, 128

def lib():
    l = native_mixer._lib
    if l is None or not hasattr(l, "srb_bus_create"):
        raise unittest.SkipTest("biblioteca nativa sin srb_bus_create")
    l.srb_bus_create.restype = ctypes.c_void_p
    l.srb_bus_create.argtypes = [SZ, ctypes.c_int, SZ]
    for n, a in (("srb_bus_start", [ctypes.c_void_p]), ("srb_bus_step", [ctypes.c_void_p]),
                 ("srb_bus_destroy", [ctypes.c_void_p]),
                 ("srb_bus_submit", [ctypes.c_void_p, ctypes.c_char_p, P, SZ]),
                 ("srb_bus_clear_source", [ctypes.c_void_p, ctypes.c_char_p]),
                 ("srb_bus_set_params", [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int] + [ctypes.c_float] * 4),
                 ("srb_bus_set_source_flags", [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint]),
                 ("srb_bus_set_output", [ctypes.c_void_p, SZ, ctypes.c_float, ctypes.c_int]),
                 ("srb_bus_set_route", [ctypes.c_void_p, SZ, ctypes.c_char_p, ctypes.c_int, ctypes.c_int]),
                 ("srb_bus_pull", [ctypes.c_void_p, SZ, P, SZ]),
                 ("srb_bus_submit_layer", [ctypes.c_void_p, ctypes.c_int, ctypes.c_char_p, P, SZ]),
                 ("srb_bus_set_exclusive_hourly", [ctypes.c_void_p, ctypes.c_int]),
                 ("srb_bus_set_pisador", [ctypes.c_void_p, ctypes.c_int, ctypes.c_float]),
                 ("srb_bus_set_fade", [ctypes.c_void_p, ctypes.c_int, ctypes.c_double, ctypes.c_double]),
                 ("srb_bus_set_ducking", [ctypes.c_void_p, ctypes.c_int] + [ctypes.c_double] * 3 + [ctypes.c_int] + [ctypes.c_double] * 5),
                 ("srb_bus_set_voice_source", [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]),
                 ("srb_bus_set_output_mode", [ctypes.c_void_p, SZ, ctypes.c_int, ctypes.c_int, ctypes.c_int]),
                 ("srb_bus_stats", [ctypes.c_void_p, SZ] + [ctypes.POINTER(ctypes.c_ulonglong)] * 3)):
        f = getattr(l, n); f.argtypes = a
        f.restype = ctypes.c_int if n in ("srb_bus_start", "srb_bus_pull") else None
    return l

def fp(a): return a.ctypes.data_as(P)

class BusEngine(unittest.TestCase):
    def test_step_matches_reference(self):
        l = lib(); rng = np.random.default_rng(3); B = 480
        for case in range(60):
            h = l.srb_bus_create(B, 48000, 2)
            ids = [s for s in ("deck_1_Principal", "deck_2_Sintonías", "deck_3_Auxiliar", "relay", "mic_1", "line_1") if rng.random() < .7] or ["mic_1"]
            blocks = {s: (rng.standard_normal((B, 2)) * .4).astype(np.float32) for s in ids}
            for s, blk in blocks.items():
                l.srb_bus_submit(h, s.encode(), fp(blk), B)
            pad0, prev, toks, duck = (float(rng.uniform(.3, 1)) for _ in range(4))
            hourly, remote = bool(rng.random() < .3), bool(rng.random() < .4)
            vols = [float(rng.uniform(0, 1.3)), float(rng.uniform(0, 1.3))]
            l.srb_bus_set_params(h, 0, 0, 0, pad0, 1.0, 1.0, 1.0)
            l.srb_bus_set_exclusive_hourly(h, int(hourly))
            l.srb_bus_set_fade(h, 1, prev * 1000.0, 1000.0)     # previous = prev
            l.srb_bus_set_fade(h, 0, toks * 1000.0, 1000.0)     # toks = toks
            l.srb_bus_set_ducking(h, 0, 0.0, 0.0, duck, 1, 0.0, 0.0, 1.0, 0.0, 0.0)  # atenuacion manual instantanea = duck
            pad = np.float32(pad0) + (np.float32(1.0) - np.float32(pad0)) * np.float32(.35)
            routes = [None, {s: bool(rng.random() < .6) for s in ids}]
            for o in range(2):
                l.srb_bus_set_output(h, o, vols[o], 0)
                l.srb_bus_set_output_mode(h, o, 1, 0, int(remote))
                if routes[o] is not None:
                    for s, ok in routes[o].items():
                        l.srb_bus_set_route(h, o, s.encode(), int(ok), 0)
            l.srb_bus_step(h)
            for o in range(2):
                out = np.empty((B, 2), dtype=np.float32)
                self.assertEqual(l.srb_bus_pull(h, o, fp(out), B), 1)
                ref = mix_output_reference(blocks, routes[o], hourly, False, remote, None, float(pad), duck, prev, toks, frozenset(), None, vols[o])
                self.assertLess(float(np.max(np.abs(out - ref))), 1e-4, f"caso {case} salida {o}")
            l.srb_bus_destroy(h)

    def test_partial_block_is_zero_padded_and_queue_is_bounded(self):
        l = lib(); B = 256
        h = l.srb_bus_create(B, 48000, 1)
        half = np.full((B // 2, 2), .25, dtype=np.float32)
        l.srb_bus_submit(h, b"deck_3_Auxiliar", fp(half), B // 2)
        l.srb_bus_step(h)
        out = np.empty((B, 2), dtype=np.float32)
        self.assertEqual(l.srb_bus_pull(h, 0, fp(out), B), 1)
        self.assertTrue(np.allclose(out[:B // 2], .25)); self.assertTrue(np.all(out[B // 2:] == 0))
        for _ in range(10): l.srb_bus_step(h)
        p, d, t = ctypes.c_ulonglong(), ctypes.c_ulonglong(), ctypes.c_ulonglong()
        l.srb_bus_stats(h, 0, ctypes.byref(p), ctypes.byref(d), ctypes.byref(t))
        self.assertEqual((p.value, t.value), (11, 11)); self.assertEqual(d.value, 7)  # cola de 3
        l.srb_bus_destroy(h)

    def test_thread_runs_at_clock_rate_and_stops(self):
        l = lib(); B = 480
        h = l.srb_bus_create(B, 48000, 1)  # 10 ms por bloque
        self.assertEqual(l.srb_bus_start(h), 1)
        got = 0; end = time.perf_counter() + 0.5
        out = np.empty((B, 2), dtype=np.float32)
        while time.perf_counter() < end:
            if l.srb_bus_pull(h, 0, fp(out), B): got += 1
            time.sleep(0.002)
        l.srb_bus_destroy(h)
        self.assertGreater(got, 35); self.assertLess(got, 60)   # ~50 esperados

    def test_layers_dry_and_variants(self):
        l = lib(); B = 128; rng = np.random.default_rng(5)
        h = l.srb_bus_create(B, 48000, 3)
        wet = (rng.standard_normal((B, 2)) * .3).astype(np.float32)
        dry = (rng.standard_normal((B, 2)) * .3).astype(np.float32)
        dly = (rng.standard_normal((B, 2)) * .3).astype(np.float32)
        l.srb_bus_submit_layer(h, 0, b"deck_3_Auxiliar", fp(wet), B)
        l.srb_bus_submit_layer(h, 1, b"deck_3_Auxiliar", fp(dry), B)
        l.srb_bus_submit_layer(h, 2, b"deck_3_Auxiliar", fp(dly), B)
        for o, (processed, variant) in enumerate(((0, 0), (1, 0), (1, 1))):
            l.srb_bus_set_output_mode(h, o, processed, variant, 0)
        l.srb_bus_step(h)
        expect = [dry, wet, dly]   # sin procesar = seca; procesada sin efecto = mojada; con delay = variante
        for o in range(3):
            out = np.empty((B, 2), dtype=np.float32)
            self.assertEqual(l.srb_bus_pull(h, o, fp(out), B), 1)
            self.assertLess(float(np.max(np.abs(out - np.clip(expect[o], -1, 1)))), 1e-6)
        l.srb_bus_destroy(h)

    def test_voice_ducking_attenuates_music(self):
        l = lib(); B = 480
        h = l.srb_bus_create(B, 48000, 1)
        music = np.full((B, 2), .5, dtype=np.float32)
        voice = np.full((B, 2), .3, dtype=np.float32)
        l.srb_bus_set_ducking(h, 1, 0.1, 500.0, 1.0, 0, 0.0, 0.0, 0.4, 0.0, 0.0)  # voz: suelo 40 %, instantaneo
        l.srb_bus_set_voice_source(h, b"mic_1", 1)
        l.srb_bus_submit_layer(h, 0, b"deck_1_Principal", fp(music), B)
        l.srb_bus_submit_layer(h, 1, b"mic_1", fp(voice), B)
        l.srb_bus_step(h)
        out = np.empty((B, 2), dtype=np.float32)
        self.assertEqual(l.srb_bus_pull(h, 0, fp(out), B), 1)
        self.assertTrue(np.allclose(out, .5 * .4, atol=1e-5))   # musica atenuada al 40 %; mic seco no esta en la mojada
        l.srb_bus_destroy(h)

if __name__ == "__main__":
    unittest.main()
