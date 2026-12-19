"""Qt plus native scheduler coverage, after the native library is built."""
from pathlib import Path
import subprocess
import sys
import unittest


@unittest.skipUnless(sys.platform == 'win32', 'Windows native scheduler build')
class PlannerHoursWindows(unittest.TestCase):
    def test_hours_can_be_paused_without_removing_them(self):
        root=Path(__file__).resolve().parents[1]
        run=subprocess.run([sys.executable,'-u',str(root/'packaging/diagnostics/planner-hours-ui.py')],
                           cwd=root,capture_output=True,text=True,errors='replace',timeout=40)
        print(run.stdout,flush=True)
        self.assertEqual(run.returncode,0,run.stdout+run.stderr)
        self.assertIn('PASS horas Planificador:',run.stdout)
