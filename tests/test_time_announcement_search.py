import datetime
import os
import sys
import tempfile
import types
import unittest
from unittest.mock import Mock, patch

if sys.platform != "win32":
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
        found = self._find(datetime.datetime(2026, 12, 9, 11, 30))
        self.assertTrue(found)
        self.assertTrue(os.path.samefile(found, path))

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

    def test_disparadores_separan_carpetas_incluso_si_falta_el_archivo(self):
        cls = main_app.RadioAutomationMainWindow
        stamp = datetime.datetime(2026, 12, 9, 23, 30)
        with tempfile.TemporaryDirectory() as manual_dir:
            automatic_path = self._create("h23m30.mp3")
            manual_path = os.path.join(manual_dir, "h11m30.mp3")
            with open(manual_path, "wb") as out:
                out.write(b"manual fixture")
            for mode in ("H", "automatic", "playlist", "normal_event", "overlay"):
                for missing in (False, True):
                    with self.subTest(mode=mode, missing=missing):
                        w = _window(12)
                        e = w.audio_engine
                        e.time_announcement_folder = self.folder
                        e.manual_time_folder = manual_dir
                        if missing:
                            if mode == "H":
                                e.manual_time_folder = os.path.join(manual_dir, "missing")
                            else:
                                e.time_announcement_folder = os.path.join(self.folder, "missing")
                        for name in ("_play_time_announcement_action", "_time_announcement_filename",
                                     "_start_automatic_hourly_announcement"):
                            setattr(w, name, types.MethodType(getattr(cls, name), w))
                        w._time_fade_args = lambda: {}
                        w._get_cached_duration = Mock(return_value=1.0)
                        w._set_deck_status = Mock()
                        w._mark_hidden_event = Mock()
                        w._drop_hourly_fade_out_for_events = Mock()
                        w._pending_scheduled_events = []
                        w._send_event_metadata = Mock()
                        w._protect_event = Mock()
                        w.list_tracks = Mock()
                        w.list_tracks.count.return_value = 0
                        w._consecutive_auto_failures = 0
                        w._crossfading = False
                        w._overlay_serial = 0
                        w._overlay_decks = []
                        w._resolve_playable_path = lambda param, *args: (param, None, None)
                        e.player_hora = Mock()
                        e.master_bus = types.SimpleNamespace()
                        e.player_principal = Mock(_play_token=7)
                        e.player_sintonias = Mock(is_playing=False)
                        e.stop_principal = Mock()
                        e.time_fades = {}
                        expected = manual_path if mode == "H" else automatic_path
                        with (patch.object(main_app.native_clock, "now", return_value=stamp),
                              patch.object(main_app.accessibility, "speak_player"),
                              patch.object(main_app, "AudioPlayerDeck") as deck):
                            if mode == "H":
                                cls._play_hour_background(w)
                                player = e.player_hora
                            elif mode == "automatic":
                                w._start_automatic_hourly_announcement(stamp)
                                player = e.player_principal
                            elif mode == "playlist":
                                w._play_time_announcement_action(advance_playlist=True, from_playlist=True)
                                player = e.player_principal
                            elif mode == "normal_event":
                                cls._execute_event_action(w, {"action": "Insertar / Reproducir Locución Horaria"})
                                player = e.player_principal
                            else:
                                cls._play_overlay_event(w, {"action": "Insertar / Reproducir Locución Horaria"})
                                player = deck.return_value
                            if missing:
                                player.play_track.assert_not_called()
                            else:
                                player.play_track.assert_called_once()
                                self.assertEqual(player.play_track.call_args.args[0], expected)


if __name__ == "__main__":
    unittest.main()
