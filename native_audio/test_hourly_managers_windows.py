"""Check the actual Windows Qt settings managers in an isolated profile."""
from pathlib import Path
import subprocess
import sys
import unittest


@unittest.skipUnless(sys.platform=='win32','Windows native audio build')
class HourlyManagersWindows(unittest.TestCase):
    def test_ad_style_managers_keep_existing_clock_settings(self):
        root=Path(__file__).resolve().parents[1]
        run=subprocess.run([sys.executable,'-u',str(root/'packaging/diagnostics/hourly-managers-ui.py')],
                           cwd=root,capture_output=True,text=True,errors='replace',timeout=45)
        print(run.stdout,flush=True)
        self.assertEqual(run.returncode,0,run.stdout+run.stderr)
        self.assertIn('PASS gestores horarios Qt:',run.stdout)
        self.assertIn('PASS Ducking dentro de Audio:',run.stdout)

    def test_profile_language_selector_persists_across_launches(self):
        root=Path(__file__).resolve().parents[1]
        run=subprocess.run([sys.executable,'-u',str(root/'packaging/diagnostics/ui-language.py')],
                           cwd=root,capture_output=True,text=True,errors='replace',timeout=90)
        print(run.stdout,flush=True)
        self.assertEqual(run.returncode,0,run.stdout+run.stderr)
        self.assertIn('PASS selector de idioma real:',run.stdout)
