"""The Publicidad preview dialog opens, lists its sections and edits only its own draft."""
import os
import sys
import unittest

if sys.platform != "win32":
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QTabWidget

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import publicidad_ui


class PublicidadPreview(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_sections_and_accessible_names(self):
        dialog = publicidad_ui.PublicidadDialog(None, None)
        tabs = dialog.findChildren(QTabWidget)[0]
        self.assertEqual([tabs.tabText(i) for i in range(tabs.count())],
                         ["Cuñas", "Horarios de publicidad", "Acciones", "Apertura", "Vista previa"])
        self.assertEqual(dialog.draft["spots"], [])
        self.assertEqual(dialog.draft["block"]["actions"], [])

    def test_rellenos_is_its_own_view_synced_with_horarios(self):
        draft = {"spots": [], "block": {"actions": []},
                 "times": [{"name": "Bloque 10", "days": "1,2", "time": "10:00:00"}],
                 "fillers": [{"name": "Mañana", "folders": ["C:/m"], "blocks": ["Bloque 10"], "windows": [{"days": [0], "start": "08:00:00", "end": "12:00:00"}]}]}
        dialog = publicidad_ui.PublicidadDialog(None, draft, "rellenos")
        tabs = dialog.findChildren(QTabWidget)[0]
        self.assertEqual([tabs.tabText(i) for i in range(tabs.count())], ["Rellenos", "Sincronización con horarios", "Relleno general"])
        lines = [dialog.sync.item(i).text() for i in range(dialog.sync.count())]
        self.assertEqual(len(lines), 2)
        self.assertIn("lunes 10:00:00: relleno Mañana", lines[0])
        self.assertIn("martes 10:00:00: sin relleno activo", lines[1])

    def test_general_filler_field_updates_draft_and_sync(self):
        draft = {"spots": [], "block": {"actions": []}, "fillers": [],
                 "times": [{"name": "Bloque 10", "days": "1", "time": "10:00:00"}]}
        dialog = publicidad_ui.PublicidadDialog(None, draft, "rellenos")
        self.assertEqual(dialog.sync.item(0).text(), "Bloque 10, lunes 10:00:00: sin relleno activo")
        dialog.general_field.setText("C:/Musica/general")
        self.assertEqual(dialog.draft["general"], ["C:/Musica/general"])
        self.assertIn("relleno general (C:/Musica/general)", dialog.sync.item(0).text())
        old = publicidad_ui.PublicidadDialog(None, {"spots": [], "times": [], "block": {"actions": []}, "general": ["a", "b"]}, "rellenos")
        self.assertEqual(old.draft["general"], ["a"])
        self.assertNotIn("general", draft)

    def test_draft_is_copied_not_shared(self):
        original = {"spots": [], "times": [], "block": {"actions": []}}
        dialog = publicidad_ui.PublicidadDialog(None, original)
        dialog.draft["block"]["opening"] = "x.mp3"
        self.assertNotIn("opening", original["block"])

    def test_menu_entry_exists_and_does_not_touch_playlist(self):
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "main_app.py"), encoding="utf-8") as stream:
            source = stream.read()
        self.assertIn('"Publicidad, vista de prueba..."', source)
        body = source.split("def _open_publicidad_preview", 1)[1].split("    def _open_settings", 1)[0]
        for forbidden in ("list_tracks", "_priority_queue", "audio_engine", "scheduler"):
            self.assertNotIn(forbidden, body)


if __name__ == "__main__":
    unittest.main()
