"""Keyboard smoke test for the isolated Qt preview. No screen reader involved."""
import importlib.util
from pathlib import Path
import os
import sys
import tempfile
import unittest

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QCheckBox, QListWidget

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
spec = importlib.util.spec_from_file_location('preview', Path(__file__).resolve().parents[2] / 'processor_preview.py')
preview = importlib.util.module_from_spec(spec)
spec.loader.exec_module(preview)
K = Qt.Key


class Keyboard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Path(self.tmp.name)/'preview.json'
        self.d = preview.ProcessorDialog(self.store, Path("test-library-placeholder"))
        self.addCleanup(self.d.close)
        self.d.show()
        self.app.processEvents()

    def key(self, key):
        focus = QApplication.focusWidget()
        self.assertIsNotNone(focus)
        QTest.keyClick(focus, key)
        self.app.processEvents()

    def test_title_keyboard_slider_spin_and_checkbox(self):
        self.assertEqual(self.d.accessibleName(), preview.TITLE)
        self.assertFalse(self.d.findChildren(QListWidget))
        initial = self.d.settings()
        self.assertEqual(tuple(initial['bands']), preview.PREVIEW_START['bands'])
        self.assertEqual(initial['gain'], preview.PREVIEW_START['gain'])
        if os.environ.get('SRB_PREVIEW_CAPTURE'):
            self.assertTrue(self.d.grab().save(os.environ['SRB_PREVIEW_CAPTURE']))
        visited = []
        for _ in range(20):
            self.key(K.Key_Tab)
            visited.append(QApplication.focusWidget())
        for slider, spin in self.d.rows:
            self.assertIn(slider, visited)
            self.assertIn(spin, visited)
            self.assertTrue(slider.accessibleName())
            slider.setFocus()
            start = spin.value()
            self.key(K.Key_Right)
            self.assertEqual(spin.value(), start+.5)
        slider, spin = self.d.rows[-1]
        self.key(K.Key_End)
        self.assertEqual(spin.value(), 24)
        self.key(K.Key_Home)
        self.assertEqual(spin.value(), -24)
        self.d.protect.setFocus()
        self.key(K.Key_Space)
        self.assertFalse(self.d.protect.isChecked())
        spin.setFocus()
        self.key(K.Key_Up)
        self.assertEqual(spin.value(), -23.5)

    def test_preview_exposes_no_live_route_controls(self):
        self.assertEqual(self.d.findChildren(QCheckBox), [self.d.protect])

    def test_single_edited_configuration_survives_dialog_reopen(self):
        self.assertFalse(self.store.exists())
        _, spin = self.d.rows[0]
        spin.setFocus()
        self.key(K.Key_Up)
        self.d.protect.setFocus()
        self.key(K.Key_Space)
        edited = self.d.settings()
        self.d.save_button.setFocus()
        self.key(K.Key_Space)
        self.assertEqual(self.d.status.text(), 'Ajustes de prueba guardados.')
        reopened = preview.ProcessorDialog(self.store, Path('test-library-placeholder'))
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.settings(), edited)
        self.assertFalse(reopened.findChildren(QListWidget))


if __name__ == '__main__':
    unittest.main()
