import unittest
import native_cycle as n


class RutasAntesDeFuentes(unittest.TestCase):
    def test_ruta_de_fuente_aun_no_registrada_no_falla(self):
        d = n.NativeCycleDriver.open(256, 48000)
        if d is None:
            self.skipTest("sin libreria nativa")
        d.add_dest("master", n.KIND_MASTER, routes={"mic_1": True, "line_1": False})
        self.assertEqual(set(d._pending_routes), {"mic_1", "line_1"})
        d.add_source("mic_1")
        d.add_source("line_1")
        self.assertEqual(d._pending_routes, {})
        d.close()


class BucleDeMezcla(unittest.TestCase):
    def test_variables_iniciales_antes_del_bucle(self):
        src = open("main_app.py", encoding="utf-8").read()
        i = src.index("def _mix_loop_impl")
        j = src.index("while not self._stop_event.is_set():", i)
        head = src[i:j]
        for v in ("toks_gain = 1.0", "previous_gain = 1.0", "event_active = False"):
            self.assertIn(v, head)


if __name__ == "__main__":
    unittest.main()
