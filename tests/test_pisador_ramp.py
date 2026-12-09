import os
import sys
import types
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication([])

import main_app  # noqa: E402


def _bus():
    bus = types.SimpleNamespace(pisador_duck=1.0)
    bus._pisador_ramp_step = types.MethodType(
        main_app.BroadcastMasterBus._pisador_ramp_step, bus)
    return bus


class PisadorRampTests(unittest.TestCase):
    """La bajada y la subida de la música con el presentador son rampas
    lineales en el tiempo, configurables, no un salto rápido."""

    def setUp(self):
        self._down = main_app.audio_config.ducking_presenter_down_ms
        self._up = main_app.audio_config.ducking_presenter_up_ms
        main_app.audio_config.ducking_presenter_down_ms = 1000
        main_app.audio_config.ducking_presenter_up_ms = 2000

    def tearDown(self):
        main_app.audio_config.ducking_presenter_down_ms = self._down
        main_app.audio_config.ducking_presenter_up_ms = self._up

    def test_bajada_lineal_en_un_segundo(self):
        bus = _bus()
        self.assertEqual(bus._pisador_ramp_step(0.2, now=1000.0), 1.0)
        self.assertAlmostEqual(bus._pisador_ramp_step(0.2, now=1000.5), 0.6)
        self.assertAlmostEqual(bus._pisador_ramp_step(0.2, now=1001.0), 0.2)
        self.assertEqual(bus._pisador_ramp_step(0.2, now=1001.5), 0.2)

    def test_subida_mas_lenta_que_bajada(self):
        bus = _bus()
        bus._pisador_ramp_step(0.2, now=1000.0)
        bus._pisador_ramp_step(0.2, now=1001.0)
        self.assertAlmostEqual(bus._pisador_ramp_step(1.0, now=1001.0), 0.2)
        self.assertAlmostEqual(bus._pisador_ramp_step(1.0, now=1002.0), 0.6)
        self.assertAlmostEqual(bus._pisador_ramp_step(1.0, now=1003.0), 1.0)

    def test_reobjetivo_a_mitad_de_rampa_continua_desde_el_valor_actual(self):
        bus = _bus()
        bus._pisador_ramp_step(0.2, now=1000.0)
        self.assertAlmostEqual(bus._pisador_ramp_step(0.2, now=1000.5), 0.6)
        # Vuelve a subir a mitad: no salta, empieza desde 0.6.
        self.assertAlmostEqual(bus._pisador_ramp_step(1.0, now=1000.5), 0.6)
        self.assertAlmostEqual(bus._pisador_ramp_step(1.0, now=1001.5), 0.8)

    def test_rampa_cero_es_instantanea(self):
        main_app.audio_config.ducking_presenter_down_ms = 0
        bus = _bus()
        self.assertEqual(bus._pisador_ramp_step(0.2, now=1000.0), 0.2)

    def test_config_por_defecto_y_limites(self):
        src = open("main_app.py", encoding="utf-8").read()
        self.assertIn("self.ducking_presenter_down_ms = 1000", src)
        self.assertIn("self.ducking_presenter_up_ms = 2000", src)
        self.assertIn('audio.get("ducking_presenter_down_ms", 1000)', src)
        self.assertIn('audio.get("ducking_presenter_up_ms", 2000)', src)
        self.assertIn('"ducking_presenter_down_ms": audio_config.ducking_presenter_down_ms', src)
        self.assertIn('duck_spin("ducking_presenter_down_ms"', src)
        self.assertIn('duck_spin("ducking_presenter_up_ms"', src)
        # El bucle de mezcla usa la rampa, no el suavizado fijo anterior.
        self.assertIn("self._pisador_ramp_step(target)", src)
        self.assertNotIn("self.pisador_duck += (target - self.pisador_duck)", src)


if __name__ == "__main__":
    unittest.main()
