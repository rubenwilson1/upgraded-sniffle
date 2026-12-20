import os
from unittest import TestCase
from PySide6.QtCore import Qt
from PySide6.QtGui import QAccessible
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFormLayout, QWidget
from overlay_music_ui import LABEL, add_overlay_music_level


class MusicOverlaySlider(TestCase):
    def test_default_and_keyboard_endpoints(self):
        app=QApplication.instance() or QApplication([])
        page=QWidget(); form=QFormLayout(page);slider=add_overlay_music_level(form,None)
        try:
            page.resize(680,100);page.show();slider.setFocus();app.processEvents()
            self.assertEqual(slider.value(),100)
            interface=QAccessible.queryAccessibleInterface(slider)
            self.assertEqual(interface.text(QAccessible.Text.Name),LABEL)
            self.assertEqual(interface.valueInterface().currentValue(),100)
            QTest.keyClick(slider,Qt.Key_Home);self.assertEqual(slider.value(),0)
            QTest.keyClick(slider,Qt.Key_Right);self.assertEqual(slider.value(),1)
            QTest.keyClick(slider,Qt.Key_PageUp);self.assertEqual(slider.value(),11)
            QTest.keyClick(slider,Qt.Key_End);self.assertEqual(slider.value(),100)
            if os.environ.get('SRB_TEST_MUSIC_SLIDER_SHOT'):
                self.assertTrue(page.grab().save(os.environ['SRB_TEST_MUSIC_SLIDER_SHOT']))
        finally:
            page.close()
