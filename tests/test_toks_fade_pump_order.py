import unittest


class ToksFadePumpOrderTests(unittest.TestCase):
    def test_toks_gain_se_actualiza_antes_de_la_bomba_nativa(self):
        """Con la bomba nativa el bucle hace continue: el fundido previo de los
        toks (y la transición remota) deben calcularse antes de sincronizar la
        bomba, o el motor C++ recibe siempre ganancia 1.0 y no hay fundido."""
        src = open("main_app.py", encoding="utf-8").read()
        pump = "            if pump_active:\n                try:\n                    self._native_pump_sync("
        toks = "toks_gain = self._toks_fade_gain(self.toks_fade_deadline"
        prev = "previous_gain = self._toks_fade_gain(prev_transition[0]"
        self.assertIn(pump, src)
        self.assertIn(toks, src)
        self.assertIn(prev, src)
        self.assertLess(src.index(toks), src.index(pump))
        self.assertLess(src.index(prev), src.index(pump))


if __name__ == "__main__":
    unittest.main()
