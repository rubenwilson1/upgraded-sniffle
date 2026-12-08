import unittest


class RandomReplenishTests(unittest.TestCase):
    def test_fila_aleatoria_en_emision_se_repone_mientras_suena(self):
        """La fila aleatoria que esta sonando muestra la siguiente seleccion
        precargada (se repone al empezar a sonar), con cualquier numero de
        filas en la lista; no solo cuando la lista tiene una unica fila."""
        src = open("main_app.py", encoding="utf-8").read()
        line = next(l for l in src.splitlines() if "repeating_random = " in l)
        self.assertIn("is_random_track_entry(raw_path)", line)
        self.assertNotIn("count == 1", line)


if __name__ == "__main__":
    unittest.main()
