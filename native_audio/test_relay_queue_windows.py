"""Measure scheduled URL relay arbitration on a disposable Windows runner."""
import os
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(sys.platform == 'win32' and os.environ.get('GITHUB_ACTIONS') == 'true'
                     and os.environ.get('RUNNER_ENVIRONMENT') == 'github-hosted'
                     and (ROOT / 'ffmpeg.exe').is_file(),
                     'Disposable Windows CI with the release FFmpeg only')
class RelayQueueWindows(unittest.TestCase):
    def test_delayed_url_waits_and_then_starts_once(self):
        script = ROOT / 'packaging' / 'diagnostics' / 'cola-retransmisiones-pcm.py'
        for mode in ('normal', 'high', 'detector', 'immediate', 'manual', 'expiry', 'priority', 'fifo', 'tone-tail'):
            with self.subTest(mode=mode):
                result = subprocess.run([sys.executable, '-X', 'faulthandler', '-u', str(script), mode],
                                        cwd=ROOT, env=dict(os.environ, QT_QPA_PLATFORM='offscreen', PYTHONUTF8='1'),
                                        capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=32)
                log = result.stdout + result.stderr
                print(log, flush=True)
                self.assertEqual(result.returncode, 0, log)
                self.assertIn('PASS cola URL', result.stdout)
