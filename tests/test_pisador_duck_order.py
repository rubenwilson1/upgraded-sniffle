import unittest


class PisadorDuckOrderTests(unittest.TestCase):
    def test_pisador_duck_se_actualiza_antes_de_la_bomba_nativa(self):
        """Con la bomba nativa el bucle hace continue: la bajada por el pisador debe
        calcularse antes, y una sola vez."""
        src = open("main_app.py", encoding="utf-8").read()
        step = "self.pisador_duck += (target - self.pisador_duck) * .35"
        self.assertEqual(src.count(step), 1)
        self.assertLess(src.index(step), src.index("            if pump_active:\n                try:\n                    self._native_pump_sync("))


if __name__ == "__main__":
    unittest.main()
