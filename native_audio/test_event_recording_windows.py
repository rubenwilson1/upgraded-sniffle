"""Real Windows CI: events with the recording checkbox must really record."""
import os
from pathlib import Path
import subprocess
import sys
import unittest


@unittest.skipUnless(sys.platform == 'win32' and os.environ.get('GITHUB_ACTIONS') == 'true'
                     and os.environ.get('RUNNER_ENVIRONMENT') == 'github-hosted',
                     'Disposable Windows CI only')
class EventRecording(unittest.TestCase):
    def test_event_recording_follows_the_event(self):
        root = Path(__file__).resolve().parents[1]
        script = root / 'packaging' / 'diagnostics' / 'event-recording.py'
        for scenario, extra in (('normal', ()), ('immediate', ()), ('overlay', ()), ('m3u', ()), ('scheduled', ()), ('during-music', ()), ('relay', ()), ('remote', ()), ('normal', ('--no-record',))):
            with self.subTest(scenario=scenario, extra=extra):
                result = subprocess.run([sys.executable, '-u', '-X', 'faulthandler', str(script), scenario, *extra],
                                        cwd=root, env=dict(os.environ, QT_QPA_PLATFORM='offscreen'),
                                        capture_output=True, text=True, timeout=70)
                self.assertEqual(result.returncode, 0, result.stdout + '\n' + result.stderr)
                self.assertIn('PASS Event recording fixture', result.stdout)
                print(result.stdout.strip(), flush=True)
