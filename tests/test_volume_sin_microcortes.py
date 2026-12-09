import unittest


class VolumeSinMicrocortesTests(unittest.TestCase):
    """Cambiar el volumen (o silenciar-con-micro) de una salida no puede
    reconstruir el motor de ciclo: la firma no los incluye y se aplican en
    caliente con set_dest_level."""

    def setUp(self):
        self.src = open("main_app.py", encoding="utf-8").read()
        self.nc = open("native_cycle.py", encoding="utf-8").read()
        self.cpp = open("native_audio/cycle_driver.cpp", encoding="utf-8").read()

    def test_la_firma_no_incluye_volumen_ni_mute(self):
        setup = self.src[self.src.index("def _native_cycle_setup"):]
        setup = setup[:setup.index("fresh.add_dest(\"master\"")]
        sig_line = next(l for l in setup.splitlines() if l.strip().startswith('sig.append(("out"'))
        self.assertNotIn("out_conf[-1][1]", sig_line)
        self.assertNotIn("out_conf[-1][2]", sig_line)

    def test_actualizacion_en_caliente_al_no_cambiar_la_firma(self):
        idx = self.src.index("if sig == self._ndriver_sig:")
        tail = self.src[idx:idx + 400]
        self.assertIn("set_dest_level(name, volume, mute)", tail)

    def test_wrapper_y_simbolo_cpp(self):
        self.assertIn("def set_dest_level(self, name, volume, mute_on_mic):", self.nc)
        self.assertIn("srb_cyc_set_dest_volume", self.nc)
        self.assertIn("SRB_EXPORT void srb_cyc_set_dest_volume", self.cpp)


if __name__ == "__main__":
    unittest.main()
