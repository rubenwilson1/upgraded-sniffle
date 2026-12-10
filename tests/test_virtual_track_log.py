import ast
import logging
import unittest


class VirtualTrackLogTests(unittest.TestCase):
    """Las pistas virtuales (tonos, toks de la hora) no deben ensuciar error.log:
    antes saltaban como "Error interno: LookupError / Pista virtual" con traceback
    aunque la reproduccion seguia bien."""

    def test_salto_virtual_no_pasa_por_el_registro_de_errores(self):
        src = open("player.py", encoding="utf-8").read()
        self.assertNotIn('raise LookupError("Pista virtual")', src)
        tree = ast.parse(src)
        # _run usa _VirtualTrackError y la captura sin registrar nada
        self.assertIn("class _VirtualTrackError(Exception):", src)
        self.assertIn("raise _VirtualTrackError()", src)
        self.assertIn("except _VirtualTrackError:\n                    pass", src)
        # el capturador silencioso va antes del generico que registra
        silent = src.index("except _VirtualTrackError:")
        generic = src.index('except Exception:\n                    logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)\n                    if file_stream is not None:')
        self.assertLess(silent, generic)

    def test_no_quedan_lookup_error_en_player(self):
        src = open("player.py", encoding="utf-8").read()
        self.assertNotIn("LookupError", src)


if __name__ == "__main__":
    unittest.main()
