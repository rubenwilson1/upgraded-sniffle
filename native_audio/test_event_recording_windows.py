"""Run the first shared programme transition checks on the Windows mixer."""
import os
from pathlib import Path
import subprocess
import sys
import unittest


class SharedProgrammeFadeWindows(unittest.TestCase):
    def test_windows(self):
        self.assertEqual(sys.platform, 'win32')
        self.assertEqual(os.environ.get('RUNNER_ENVIRONMENT'), 'github-hosted')
        root = Path(__file__).resolve().parents[1]
        folder = root / 'packaging/diagnostics'
        cases = [('fundidos-controles.py', []),
                 ('programme-local-shared-fade.py', ['planificador']),
                 ('programme-local-shared-fade.py', ['informativo', '--folder']),
                 ('programme-local-shared-fade.py', ['enlatado', '--folder']),
                 ('publicidad-entrada-fundidos.py', ['publicidad', '--return-to-playlist'])]
        for probe, extra in cases:
            with self.subTest(probe=probe, extra=extra):
                result = subprocess.run([sys.executable, '-u', str(folder / probe), *extra], cwd=root,
                    env=dict(os.environ, PYTHONUTF8='1', QT_QPA_PLATFORM='offscreen'),
                    capture_output=True, text=True, errors='replace', timeout=45)
                print(result.stdout, result.stderr, flush=True)
                self.assertEqual(result.returncode, 0)
