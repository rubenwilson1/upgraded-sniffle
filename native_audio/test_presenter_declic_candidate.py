"""Run the real PCM handoff and clean shutdown on disposable Windows CI."""
import os
from pathlib import Path
import subprocess
import sys
import unittest


@unittest.skipUnless(sys.platform == 'win32' and os.environ.get('GITHUB_ACTIONS') == 'true'
                     and os.environ.get('RUNNER_ENVIRONMENT') == 'github-hosted',
                     'Disposable Windows CI only')
class PresenterDeclicCandidate(unittest.TestCase):
    def test_unheard_voice_handoff_and_shutdown(self):
        root = Path(__file__).resolve().parents[1]
        script = root / 'packaging' / 'diagnostics' / 'presenter-before-voice-pcm.py'
        for scenario, ramp in (('not-yet-audible', '0'), ('silent', '0'), ('off', '0')):
            with self.subTest(scenario=scenario, ramp=ramp):
                result = subprocess.run([sys.executable, '-u', '-X', 'faulthandler', str(script), scenario,
                                         '--ramp', ramp, '--expected-clean'], cwd=root,
                                        env=dict(os.environ, QT_QPA_PLATFORM='offscreen'),
                                        capture_output=True, text=True, timeout=55)
                self.assertEqual(result.returncode, 0, result.stdout + '\n' + result.stderr)
                self.assertIn('BEFORE VOICE ' + scenario, result.stdout)
                self.assertIn('PASS Presenter PCM fixture engine shutdown', result.stdout)
                print(result.stdout.strip(), flush=True)
