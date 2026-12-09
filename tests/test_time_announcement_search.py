import datetime
import os
import sys
import tempfile
import types
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication([])

import main_app  # noqa: E402


def _window(format_=24):
    w = types.SimpleNamespace(
        audio_engine=types.SimpleNamespace(time_announcement_format=format_))
    cls = main_app.RadioAutomationMainWindow
    w._TIME_ANNOUNCEMENT_EXTENSIONS = cls._TIME_ANNOUNCEMENT_EXTENSIONS
    w._time_announcement_names = types.MethodType(cls._time_announcement_names, w)
    w._find_time_announcement = types.MethodType(cls._find_time_announcement, w)
    return w


class TimeAnnouncementSearchTests(unittest.TestCase):
    """La busqueda de la locucion horaria no debe dar falsos 'no encontrado':
    cubre carpetas (manual y principal), mayusculas, espacios, extensiones
    distintas de .mp3 y nombres en formato 12/24 horas."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def _create(self, name):
        path = os.path.join(self.folder, name)
        with open(path, "wb") as fh:
            fh.write(b"x")
        return path

    def _find(self, now, format_=24, *folders):
        return _window(format_)._find_time_announcement(
            now, *(folders or (self.folder,)))

    def test_nombre_exacto(self):
        path = self._create("h11m30.mp3")
        self.assertEqual(self._find(datetime.datetime(2026, 12, 9, 11, 30)), path)

    def test_mayusculas(self):
        path = self._create("H11M30.MP3")
        self.assertEqual(self._find(datetime.datetime(2026, 12, 9, 11, 30)), path)

    def test_otra_extension(self):
        path = self._create("h11m30.wav")
        self.assertEqual(self._find(datetime.datetime(2026, 12, 9, 11, 30)), path)

    def test_espacios_en_el_nombre(self):
        path = self._create("h11m30 .mp3")
        self.assertEqual(self._find(datetime.datetime(2026, 12, 9, 11, 30)), path)

    def test_formato_12_encuentra_nombre_24h(self):
        # Configurado en 12 horas pero el archivo esta nombrado en 24: a las
        # 23:30 debe encontrar h23m30 en lugar de avisar de h11m30.
        path = self._create("h23m30.mp3")
        self.assertEqual(
            self._find(datetime.datetime(2026, 12, 9, 23, 30), format_=12), path)

    def test_formato_12_prioriza_su_nombre(self):
        path = self._create("h11m30.mp3")
        self._create("h23m30.mp3")
        self.assertEqual(
            self._find(datetime.datetime(2026, 12, 9, 23, 30), format_=12), path)

    def test_formato_24_encuentra_nombre_12h(self):
        path = self._create("h11m30.mp3")
        self.assertEqual(
            self._find(datetime.datetime(2026, 12, 9, 23, 30), format_=24), path)

    def test_medianoche_12h(self):
        path = self._create("h12m00.mp3")
        self.assertEqual(
            self._find(datetime.datetime(2026, 12, 9, 0, 0), format_=12), path)

    def test_carpeta_manual_tiene_prioridad(self):
        with tempfile.TemporaryDirectory() as other:
            manual = os.path.join(other, "h11m30.mp3")
            with open(manual, "wb") as fh:
                fh.write(b"x")
            self._create("h11m30.mp3")
            found = _window(24)._find_time_announcement(
                datetime.datetime(2026, 12, 9, 11, 30), other, self.folder)
            self.assertEqual(found, manual)

    def test_no_encontrado_devuelve_vacio(self):
        self.assertEqual(
            self._find(datetime.datetime(2026, 12, 9, 11, 30)), "")

    def test_carpeta_inexistente_no_rompe(self):
        self.assertEqual(
            self._find(datetime.datetime(2026, 12, 9, 11, 30),
                       24, os.path.join(self.folder, "no-existe")), "")

    def test_las_rutas_de_reproduccion_buscan_en_ambas_carpetas(self):
        src = open("main_app.py", encoding="utf-8").read()
        action = src.index("def _play_time_announcement_action")
        overlay = src.index("def _play_overlay_event")
        self.assertIn("manual_time_folder", src[action:action + 3000])
        self.assertIn("manual_time_folder", src[overlay:overlay + 3000])


if __name__ == "__main__":
    unittest.main()
