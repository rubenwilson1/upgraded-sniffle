"""Prove the Shift+R shortcut without sending speech to a real screen reader."""
import os
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(sys.platform == 'win32' and os.environ.get('GITHUB_ACTIONS') == 'true'
                     and os.environ.get('RUNNER_ENVIRONMENT') == 'github-hosted'
                     and (ROOT / 'ffmpeg.exe').is_file(), 'Disposable Windows audio CI only')
class RecordedDurationWindows(unittest.TestCase):
    def test_announce_without_interrupting_recording(self):
        script = ROOT / 'packaging' / 'diagnostics' / 'aviso-tiempo-grabado.py'
        for mode in ('native', 'fallback'):
            with self.subTest(mode=mode):
                proof = subprocess.run([sys.executable, '-X', 'faulthandler', '-u', str(script), mode],
                                       cwd=ROOT, env=dict(os.environ, QT_QPA_PLATFORM='offscreen', PYTHONUTF8='1'),
                                       capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=28)
                log = proof.stdout + proof.stderr
                print(log, flush=True)
                self.assertEqual(proof.returncode, 0, log)
                self.assertIn('grabación automática y sin grabación ' + mode, proof.stdout)
