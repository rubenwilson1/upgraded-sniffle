"""Autocomprobacion del motor C++ (native_selfcheck.run): en el sandbox debe
pasar entera y producir un informe con todas las secciones."""
import os
import sys
import unittest

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, ROOT)
import native_mixer
import native_selfcheck


@unittest.skipIf(native_mixer._lib is None, "sin libreria nativa")
class NativeSelfcheckTest(unittest.TestCase):

    def test_selfcheck_completo(self):
        ok, informe = native_selfcheck.run()
        for seccion in ("S1 biblioteca", "S2 mezcla", "S3 ducking",
                        "S4 colas", "S5 bomba"):
            self.assertIn(seccion, informe)
        self.assertIn("RESULTADO: TODO CORRECTO", informe)
        self.assertTrue(ok)

    def test_selfcheck_repetible(self):
        # Los drivers y colas se crean y destruyen limpiamente entre ejecuciones.
        ok1, _ = native_selfcheck.run()
        ok2, _ = native_selfcheck.run()
        self.assertTrue(ok1 and ok2)


if __name__ == "__main__":
    unittest.main()
