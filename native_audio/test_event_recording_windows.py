"""Isolated Windows native timing proof for one prearmed hourly overlay."""
import os
from pathlib import Path
import subprocess
import sys
import unittest


@unittest.skipUnless(sys.platform=='win32' and os.environ.get('RUNNER_ENVIRONMENT')=='github-hosted',
                     'Disposable Windows CI only')
class NativeHourlyOverlayTiming(unittest.TestCase):
    def test_real_clock_and_native_output_destinations(self):
        root=Path(__file__).resolve().parents[1]
        fixture=root/'packaging'/'diagnostics'/'toks-native-clock-lab.py'
        for route in ('relay','remote','motor-parado','procesado-callback','fifo-interfaz','fifo-python'):
            with self.subTest(route=route):
                p=subprocess.run([sys.executable,'-u',str(fixture),route],cwd=root,
                                 env=dict(os.environ,QT_QPA_PLATFORM='offscreen'),capture_output=True,text=True,
                                 errors='replace',timeout=30)
                self.assertEqual(p.returncode,0,p.stdout+'\n'+p.stderr)
                self.assertIn('PIPS-UTC '+route,p.stdout)
                print(p.stdout.strip(),flush=True)
