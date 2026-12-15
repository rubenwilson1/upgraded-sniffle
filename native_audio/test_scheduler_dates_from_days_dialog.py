"""Fechas de emisión desde el ajuste de días: cero días + fechas programa por
fecha, sin recurrencia semanal accidental (Rubén, 15 dic 2026)."""
import ast
import datetime
import os
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import native_scheduler

if sys.platform != 'win32':
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parents[1]


def at(day, h, m, s, year=2026, month=12):
    return datetime.datetime(year, month, day, h, m, s)


class Dispatch(unittest.TestCase):
    def test_dates_with_zero_weekdays_fire_only_on_those_dates(self):
        ev = {"name": "a", "emission_dates": ["2026-12-25"],
              "schedules": [{"time": "12:00", "days": []}]}
        self.assertEqual(native_scheduler.due_events([ev], at(25, 12, 0, 0)), [ev])
        self.assertEqual(native_scheduler.due_events([ev], at(26, 12, 0, 0)), [])
        self.assertEqual(native_scheduler.due_events([ev], at(28, 12, 0, 0)), [])
        self.assertEqual(native_scheduler.due_events([ev], at(25, 12, 0, 1)), [])

    def test_zero_days_and_zero_dates_never_fires(self):
        ev = {"name": "a", "schedules": [{"time": "12:00", "days": []}]}
        self.assertEqual(native_scheduler.due_events([ev], at(25, 12, 0, 0)), [])

    def test_dates_still_replace_marked_weekdays(self):
        ev = {"name": "a", "emission_dates": ["2026-12-25"],
              "schedules": [{"time": "12:00", "days": [0]}]}
        self.assertEqual(native_scheduler.due_events([ev], at(25, 12, 0, 0)), [ev])
        self.assertEqual(native_scheduler.due_events([ev], at(28, 12, 0, 0)), [])


class DayDialog(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _make(self, selected_dates):
        src = (ROOT / 'main_app.py').read_text(encoding='utf-8')
        tree = ast.parse(src)
        dlg = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'RadioScheduler')
        fn = next(n for n in dlg.body if isinstance(n, ast.FunctionDef) and n.name == '_add_event_dialog')
        edit_days = next(n for n in ast.walk(fn) if isinstance(n, ast.FunctionDef) and n.name == 'edit_days')
        calls = []
        ns = {}
        import main_app as m
        from PySide6.QtWidgets import QDialog, QVBoxLayout, QCheckBox, QPushButton, QDialogButtonBox, QMessageBox, QLabel
        from PySide6.QtCore import Qt
        warnings = []
        ns.update(QDialog=QDialog, QVBoxLayout=QVBoxLayout, QCheckBox=QCheckBox, QPushButton=QPushButton,
                  QDialogButtonBox=QDialogButtonBox, QMessageBox=QMessageBox, QLabel=QLabel, Qt=Qt,
                  diag=None, selected_days=[1], selected_dates=selected_dates,
                  refresh_schedule_buttons=lambda: None,
                  edit_dates=lambda: calls.append('dates'),
                  day_names=('Lunes','Martes','Miércoles','Jueves','Viernes','Sábado','Domingo'),
                  date_button=type('B',(),{'text':lambda self:'Fechas de emisión... (1 fechas; días de semana ignorados)'})(),
                  settings_dialog=None)
        class FakeMsg:
            @staticmethod
            def warning(*a, **k): calls.append('warn')
        ns['QMessageBox'] = FakeMsg
        ns['diag'] = None
        exec(compile(ast.Module(body=[edit_days], type_ignores=[]), 'days', 'exec'), ns)
        return ns, calls, warnings

    def test_dates_button_inside_day_dialog_and_zero_days_allowed_with_dates(self):
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QCheckBox, QDialog, QDialogButtonBox, QPushButton
        real_exec = QDialog.exec
        for dates, expect_accept in ((['2026-12-25'], True), ([], False)):
            with self.subTest(dates=dates):
                ns, calls, _ = self._make(dates)
                def drive(child):
                    buttons = child.findChildren(QPushButton)
                    btn = next(b for b in buttons if b.text().startswith('Fechas de emisión...'))
                    btn.click()  # abre el editor de fechas desde el ajuste de días
                    for c in child.findChildren(QCheckBox):
                        c.setChecked(False)
                    box = child.findChild(QDialogButtonBox)
                    box.button(QDialogButtonBox.StandardButton.Ok).click()
                QDialog.exec = lambda self: (drive(self), self.result())[1]
                try:
                    ns['edit_days']()
                finally:
                    QDialog.exec = real_exec
                if expect_accept:
                    self.assertEqual(calls, ['dates'])
                    self.assertEqual(ns['selected_days'], [])
                else:
                    self.assertEqual(calls, ['dates', 'warn'])  # aviso y sin aceptar
                    self.assertEqual(ns['selected_days'], [1])
        src = (ROOT / 'main_app.py').read_text(encoding='utf-8')
        self.assertIn('dates_in_days.clicked.connect(open_dates_from_days)', src)
        self.assertNotIn('d_layout.addRow(date_button)', src)


if __name__ == '__main__':
    unittest.main()
