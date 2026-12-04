import os, sys, time, unittest
from types import SimpleNamespace as NS
import numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import native_bus

class Deck:
    def __init__(self, sid, playing=True): self.source_id, self.is_playing, self._play_token = sid, playing, 1

def make_cfg():
    names = ("principal", "master2", "monitor", "monitor2")
    cfg = NS(output_routes={n: {f"{k}_{i}": True for k in ("mic", "line") for i in range(1, 5)} for n in names},
             output_processed={n: True for n in names}, output_volumes={n: 100 for n in names},
             output_effects={n: {"delay": False, "reverb": False, "vst": False} for n in names},
             mute_on_mic={n: False for n in names},
             ducking_voice_enabled=False, ducking_voice_threshold_db=-30.0, ducking_voice_hold_ms=0,
             ducking_attenuation_pct=100, ducking_manual_down_ms=0, ducking_manual_up_ms=0,
             ducking_voice_pct=100, ducking_voice_down_ms=0, ducking_voice_up_ms=0, ducking_voice_sources=())
    return cfg

def make_state():
    return NS(pisador_source=None, pisador_gain=1.0, toks_fade_deadline=0.0, toks_fade_duration=5.0,
              toks_intro_source=None, toks_music_sources=frozenset())

class T(unittest.TestCase):
    def setUp(self):
        self.B = 256
        self.nb = native_bus.NativeBus.open(self.B, 48000, make_cfg().output_routes)
        if self.nb is None: self.skipTest("sin biblioteca nativa")
    def tearDown(self): self.nb.close()

    def test_basic_mix_volume_and_mute(self):
        cfg, st = make_cfg(), make_state()
        cfg.output_volumes["master2"] = 50
        cfg.mute_on_mic["monitor"] = True; cfg.mic1_active = True
        a = np.full((self.B, 2), .4, np.float32); b = np.full((self.B, 2), .2, np.float32)
        for sid, x in (("deck_1_Principal", a), ("deck_3_Auxiliar", b)):
            self.nb.submit("wet", sid, x); self.nb.submit("dry", sid, x)
        self.nb.sync(cfg, st); self.nb.step()
        self.assertTrue(np.allclose(self.nb.pull("principal"), .6, atol=1e-6))
        self.assertTrue(np.allclose(self.nb.pull("master2"), .3, atol=1e-6))
        self.assertTrue(np.allclose(self.nb.pull("monitor"), 0, atol=1e-6))

    def test_routes_event_and_toks(self):
        cfg, st = make_cfg(), make_state()
        cfg.output_routes["principal"]["mic_1"] = False
        x = np.full((self.B, 2), .1, np.float32)
        for sid in ("mic_1", "deck_2_Sintonías", "deck_3_Auxiliar"):
            self.nb.submit("wet", sid, x); self.nb.submit("dry", sid, x)
        st.toks_music_sources = frozenset({"deck_3_Auxiliar"})
        st.toks_fade_deadline = time.monotonic() + 2.5; st.toks_fade_duration = 5.0
        self.nb.sync(cfg, st); self.nb.step()
        out = self.nb.pull("principal")      # mic_1 excluido; Sintonias 0.1 + Auxiliar 0.1*~0.5
        self.assertTrue(np.allclose(out, .1 + .1 * .5, atol=2e-2), float(out[0, 0]))
        st.toks_fade_deadline = 0.0
        for sid in ("mic_1", "deck_2_Sintonías", "deck_3_Auxiliar"):
            self.nb.submit("wet", sid, x); self.nb.submit("dry", sid, x)
        self.nb.sync(cfg, st); self.nb.step()
        self.assertTrue(np.allclose(self.nb.pull("principal"), .2, atol=1e-6))

    def test_pisador_and_exclusive_hourly(self):
        cfg, st = make_cfg(), make_state()
        st.pisador_source = Deck("pis"); st.pisador_gain = .2
        x = np.full((self.B, 2), .5, np.float32)
        self.nb.submit("wet", "deck_1_Principal", x); self.nb.submit("dry", "deck_1_Principal", x)
        self.nb.sync(cfg, st); self.nb.step()
        v = float(self.nb.pull("principal")[0, 0])
        self.assertAlmostEqual(v, .5 * (1 + (.2 - 1) * .35), places=5)

    def test_backlog_is_bounded_to_half_second(self):
        x = np.full((4800, 2), .1, np.float32)
        for _ in range(10): self.nb.submit("wet", "deck_3_Auxiliar", x)   # 1 s
        cfg, st = make_cfg(), make_state()
        n = 0
        for _ in range(400):
            self.nb.sync(cfg, st); self.nb.step()
            o = self.nb.pull("principal")
            while o is not None and self.nb.pull("principal") is not None: pass
            n += 1 if o is not None and float(o[0, 0]) > 0 else 0
        self.assertLessEqual(n, 24000 // self.B + 2)

if __name__ == "__main__":
    unittest.main()
