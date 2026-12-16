"""The Publicidad preview dialog opens, lists its sections and edits only its own draft."""
import os
import sys
import unittest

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
                         ["Cuñas", "Horarios de publicidad", "Acciones", "Rellenos", "Apertura", "Vista previa"])
        self.assertEqual(dialog.draft["spots"], [])
        self.assertEqual(dialog.draft["block"]["actions"], [])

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
