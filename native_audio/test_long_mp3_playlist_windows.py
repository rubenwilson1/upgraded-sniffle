"""Measure a delayed local MP3 handoff in the actual encoder output."""
import os
from pathlib import Path
import subprocess
import sys
import unittest


@unittest.skipUnless(sys.platform == 'win32' and os.environ.get('RUNNER_ENVIRONMENT') == 'github-hosted',
                     'Disposable Windows CI only')
class LongLocalMp3Playlist(unittest.TestCase):
    def test_precarga_mp3_avoids_a_cold_open_gap_without_changing_fades(self):
        root = Path(__file__).resolve().parents[1]
        harness = root / 'packaging' / 'diagnostics' / 'latency-playlist-pcm.py'
        command = [sys.executable, '-u', '-X', 'faulthandler', str(harness), 'principal',
                   '--duration', '2.5', '--out', '0', '--overlap', '0', '--delay', '.22',
                   '--long-local-mp3', '--silence-db=-50']
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', SRB_TRIAL_ROOT=str(root),
                   OPENBLAS_NUM_THREADS='1', PYTHONUTF8='1')
        for extra in (('--cold',), (), ('--change-queue', '--warm-change')):
            with self.subTest(extra=extra):
                result = subprocess.run([*command, *extra], cwd=root, env=env,
                                        capture_output=True, text=True, encoding='utf-8', errors='replace',
                                        timeout=35)
                self.assertEqual(result.returncode, 0, result.stdout + '\n' + result.stderr)
                report = next((line for line in result.stdout.splitlines()
                               if line.startswith('PASS long local MP3 ')), None)
                self.assertIsNotNone(report, result.stdout)
                print(report, flush=True)
