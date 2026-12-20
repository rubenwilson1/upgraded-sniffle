"""Windows lab only: compare true sample-gated ingress against Qt dispatch."""
import os
from pathlib import Path
import subprocess
import sys
import unittest


@unittest.skipUnless(sys.platform=='win32' and os.environ.get('RUNNER_ENVIRONMENT')=='github-hosted',
                     'Disposable Windows CI only')
class PreparedVoiceIngress(unittest.TestCase):
    def test_prepared_ingress_and_negative_controls(self):
        root=Path(__file__).resolve().parents[1]
        script=root/'packaging'/'diagnostics'/'voice-prepared-ingress.py'
        for case in ('gui','prepared','stream','cancel','priority','excluded','expired','unready'):
            with self.subTest(case=case):
                p=subprocess.run([sys.executable,'-u',str(script),case],cwd=root,
                                 env=dict(os.environ,QT_QPA_PLATFORM='offscreen'),capture_output=True,text=True,
                                 errors='replace',timeout=40)
                self.assertEqual(p.returncode,0,p.stdout+'\n'+p.stderr)
                self.assertIn('PREPARED-INGRESS '+case,p.stdout)
                print(p.stdout.strip(),flush=True)
