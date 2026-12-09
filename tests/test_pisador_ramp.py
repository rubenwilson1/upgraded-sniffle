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

    def test_rampa_propia_del_locutor_tiene_prioridad(self):
        # La regla del locutor puede llevar sus tiempos junto al nivel de música;
        # se aplican en lugar de los generales de Ducking.
        bus = _bus()
        bus.pisador_ramp_ms = (4000, 6000)
        bus._pisador_ramp_step(0.2, now=1000.0)
        self.assertAlmostEqual(bus._pisador_ramp_step(0.2, now=1001.0), 0.8)
        bus._pisador_ramp_step(0.2, now=1004.0)
        self.assertAlmostEqual(bus.pisador_duck, 0.2)
        bus._pisador_ramp_step(1.0, now=1004.0)
        self.assertAlmostEqual(bus._pisador_ramp_step(1.0, now=1007.0), 0.6)
        bus._pisador_ramp_step(1.0, now=1010.0)
        self.assertAlmostEqual(bus.pisador_duck, 1.0)

    def test_rampa_parcial_del_locutor_completa_con_los_generales(self):
        bus = _bus()
        bus.pisador_ramp_ms = (None, 6000)
        bus._pisador_ramp_step(0.2, now=1000.0)
        self.assertAlmostEqual(bus._pisador_ramp_step(0.2, now=1000.5), 0.6)
        bus._pisador_ramp_step(0.2, now=1001.0)
        bus._pisador_ramp_step(1.0, now=1001.0)
        self.assertAlmostEqual(bus._pisador_ramp_step(1.0, now=1004.0), 0.6)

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
        # Los tiempos del locutor viajan con la locución hasta el bus.
        self.assertIn('"down_ms": rule["songs"].get("down_ms")', src)
        self.assertIn('bus.pisador_ramp_ms = (pending.get("down_ms"), pending.get("up_ms"))', src)

    def test_controles_junto_al_nivel_de_musica_del_locutor(self):
        import presentador
        import presentador_ui
        rule = presentador.normalize_rule({"name": "x"})
        self.assertEqual(rule["songs"]["down_ms"], 1000)
        self.assertEqual(rule["songs"]["up_ms"], 2000)
        rule = presentador.normalize_rule({"name": "x", "songs": {"down_ms": "500", "up_ms": 99999}})
        self.assertEqual(rule["songs"]["down_ms"], 500)
        self.assertEqual(rule["songs"]["up_ms"], 10000)
        src = open("presentador_ui.py", encoding="utf-8").read()
        songs = src.index("def _build_songs")
        level = src.index("self.songs_level = ", songs)
        down = src.index("self.songs_down = ", songs)
        up = src.index("self.songs_up = ", songs)
        end = src.index("def _build_schedules", songs)
        # Junto al control de volumen: justo después y en la misma página.
        self.assertLess(level, down)
        self.assertLess(down, up)
        self.assertLess(up, end)
        self.assertIn("setAccessibleName", src[down:end])
        value = src.index("def value", end)
        self.assertIn('"down_ms": self.songs_down.value()', src[value:value + 3000])
        self.assertIn('"up_ms": self.songs_up.value()', src[value:value + 3000])


if __name__ == "__main__":
    unittest.main()
