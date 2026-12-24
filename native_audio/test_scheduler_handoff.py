import unittest
from pathlib import Path

from scheduler_handoff import add_handoff_settings, saved_handoff_seconds


class SchedulerHandoffSettings(unittest.TestCase):
    def test_saved_values_keep_inheritance_distinct_from_zero(self):
        for invalid in (None, True, '', '0.5', float('nan'), float('inf')):
            self.assertIsNone(saved_handoff_seconds(invalid))
        self.assertEqual(saved_handoff_seconds(0), 0)
        self.assertEqual(saved_handoff_seconds(.1251), .13)
        self.assertEqual(saved_handoff_seconds(33), 30)

    def test_keyboard_controls_and_accessible_names(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QApplication, QFormLayout, QTabWidget, QWidget
        app = QApplication.instance() or QApplication([])
        categories = QTabWidget()
        sections = QTabWidget()
        other, scheduler = QWidget(), QWidget()
        duration_row = QFormLayout(scheduler)
        inherit, duration = add_handoff_settings(duration_row, None)
        sections.addTab(other, 'Reproductores')
        sections.addTab(scheduler, 'Planificador')
        categories.addTab(sections, 'Sistema')
        categories.addTab(QWidget(), 'Audio')
        categories.show()
        categories.raise_()
        categories.activateWindow()
        self.assertTrue(QTest.qWaitForWindowActive(categories, 2000))
        app.processEvents()
        sections.tabBar().setFocus()
        QTest.keyClick(sections.tabBar(), Qt.Key_Right)
        self.assertEqual(sections.tabText(sections.currentIndex()), 'Planificador')
        self.assertTrue(inherit.isChecked())
        self.assertFalse(duration.isEnabled())
        inherit.setFocus(Qt.TabFocusReason)
        self.assertTrue(inherit.hasFocus())
        QTest.keyClick(inherit, Qt.Key_Space)
        self.assertTrue(duration.isEnabled())
        QTest.keyClick(inherit, Qt.Key_Tab)
        app.processEvents()
        self.assertTrue(duration.hasFocus() or duration.lineEdit().hasFocus())
        QTest.keyClick(duration, Qt.Key_Up)
        self.assertAlmostEqual(duration.value(), .13)
        QTest.keyClick(duration, Qt.Key_Up)
        self.assertAlmostEqual(duration.value(), .14)
        QTest.keyClick(duration, Qt.Key_Down)
        self.assertAlmostEqual(duration.value(), .13)
        self.assertIn('en segundos', duration.accessibleName())
        self.assertIn('Cero', duration.accessibleDescription())
        saved = duration.value()
        reopened, number = add_handoff_settings(QFormLayout(), saved)
        self.assertFalse(reopened.isChecked())
        self.assertAlmostEqual(number.value(), saved)
        categories.close()

    def test_real_dialog_places_planificador_inside_sistema_and_wires_storage(self):
        src = Path('main_app.py').read_text(encoding='utf-8')
        self.assertIn('system_tabs.addTab(scheduler_tab, "Planificador")', src)
        self.assertIn("self.tabs.addTab(system_tabs, ui_text('Sistema'))", src)
        self.assertIn('sched.get("immediate_music_handoff_seconds")', src)
        self.assertIn('None if self.handoff_inherit.isChecked() else self.handoff_seconds.value()', src)
