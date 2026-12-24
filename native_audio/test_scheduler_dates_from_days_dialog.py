"""Fechas de emisión desde el ajuste de días: cero días + fechas programa por
fecha, sin recurrencia semanal accidental (Rubén, 15 dic 2026)."""
import datetime
import os
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import native_scheduler

if sys.platform != 'win32':
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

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


class DateDialog(unittest.TestCase):
    def test_dates_can_be_edited_from_the_live_planner(self):
        import subprocess
        diagnostic = ROOT / 'packaging' / 'diagnostics' / 'planner-date-ui.py'
        run = subprocess.run([sys.executable,'-u',str(diagnostic)],cwd=ROOT,
                             capture_output=True,text=True,errors='replace',timeout=40)
        print(run.stdout,flush=True)
        self.assertEqual(run.returncode,0,run.stdout+run.stderr)
        self.assertIn('PASS fechas Planificador:',run.stdout)


if __name__ == '__main__':
    unittest.main()
