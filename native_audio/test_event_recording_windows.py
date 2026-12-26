"""Check the already-running synthetic receiver using the Windows audio mixer."""
import os
from pathlib import Path
import subprocess
import sys
import unittest


class WarmReceiverWindows(unittest.TestCase):
    def test_windows(self):
        self.assertEqual(sys.platform, 'win32')
        self.assertEqual(os.environ.get('RUNNER_ENVIRONMENT'), 'github-hosted')
        root = Path(__file__).resolve().parents[1]
        probe = root / 'packaging/diagnostics/latencia-receptor-continuo.py'
        for phase in (19, 37):
            for extra in (['--previous', '.3', '--control'], ['--previous', '.3', '--shared-take'],
                          ['--previous', '.3', '--late-ingress'],
                          ['--previous', '.3', '--shared-take', '--event-fade', '.10']):
                with self.subTest(phase=phase, extra=extra):
                    result = subprocess.run([sys.executable, '-u', str(probe), '--phase', str(phase), *extra],
                        cwd=root, env=dict(os.environ, PYTHONUTF8='1', QT_QPA_PLATFORM='offscreen'),
                        capture_output=True, text=True, errors='replace', timeout=18)
                    print(result.stdout, result.stderr, flush=True)
                    self.assertEqual(result.returncode, 0)
                    self.assertEqual(result.stdout.count('RECEIVER-TIMING '), 1)
