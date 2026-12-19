"""Verify independent scheduled recording and inert legacy Planner recording flags."""
import os
from pathlib import Path
import subprocess
import sys
import unittest


@unittest.skipUnless(sys.platform == 'win32' and os.environ.get('GITHUB_ACTIONS') == 'true'
                     and os.environ.get('RUNNER_ENVIRONMENT') == 'github-hosted',
                     'Disposable Windows CI only')
class EventRecording(unittest.TestCase):
    def test_automatic_recording_and_legacy_flags(self):
        root = Path(__file__).resolve().parents[1]
        scripts = root / 'packaging' / 'diagnostics'
        cases = [('recording-schedule.py', (), 'WAV real cruza medianoche sin Planificador')]
        cases.extend(('event-recording.py', (scenario,), 'PASS Planificador legado')
                     for scenario in ('normal', 'immediate', 'overlay', 'm3u', 'scheduled', 'during-music', 'relay', 'remote'))
        for script, args, marker in cases:
            with self.subTest(script=script, args=args):
                result = subprocess.run([sys.executable, '-u', '-X', 'faulthandler', str(scripts/script), *args],
                                        cwd=root, env=dict(os.environ, QT_QPA_PLATFORM='offscreen'),
                                        capture_output=True, text=True, timeout=70)
                self.assertEqual(result.returncode, 0, result.stdout + '\n' + result.stderr)
                self.assertIn(marker, result.stdout)
                print(result.stdout.strip(), flush=True)
