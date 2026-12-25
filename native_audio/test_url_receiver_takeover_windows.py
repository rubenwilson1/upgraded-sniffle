"""The dev installer must pass both programme handoff directions with no hardware."""
import os
from pathlib import Path
import subprocess
import sys
import unittest


@unittest.skipUnless(sys.platform == 'win32' and os.environ.get('GITHUB_ACTIONS') == 'true'
                     and os.environ.get('RUNNER_ENVIRONMENT') == 'github-hosted',
                     'Disposable Windows CI only')
class UrlReceiverTakeover(unittest.TestCase):
    def test_old_url_cannot_return_under_an_active_receiver(self):
        root = Path(__file__).resolve().parents[1]
        harness = root / 'packaging' / 'diagnostics' / 'relevo-url-recepcion-pcm.py'
        for mode in ('native', 'split', 'python'):
            with self.subTest(mode=mode):
                proof = subprocess.run([sys.executable, '-u', '-X', 'faulthandler', str(harness), str(root), mode],
                                       cwd=root, env=dict(os.environ, QT_QPA_PLATFORM='offscreen'),
                                       capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=40)
                if proof.returncode != 0:
                    print(f'{mode}: child returned {proof.returncode}\n{proof.stdout}\n{proof.stderr}', flush=True)
                self.assertEqual(proof.returncode, 0, proof.stdout + '\n' + proof.stderr)
                self.assertIn(mode + ' PASS: URL waits for receiver tone', proof.stdout)
                print(proof.stdout.strip(), flush=True)
