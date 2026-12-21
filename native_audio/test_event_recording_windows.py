"""Isolated Windows lab: existing app, shared signal clock and output PCM."""
import os
from pathlib import Path
import subprocess
import sys
import unittest


@unittest.skipUnless(sys.platform=='win32' and os.environ.get('RUNNER_ENVIRONMENT')=='github-hosted',
                     'Disposable Windows CI only')
class IntegratedProgrammePips(unittest.TestCase):
    def test_actual_app_signal_ownership_and_effect_routes(self):
        root=Path(__file__).resolve().parents[1]
        fixture=root/'packaging'/'diagnostics'/'toks-integrated-clock-pcm.py'
        cases=[(x,) for x in ('overlay','effect','excluded','volume-edit','normal','rebuild',
                              'hourly-voice','source-dsp','source-legacy-flag','normal-to-overlay','agc','procesor','programme-slider','programme-outputs')]
        cases.extend((x,'--legacy') for x in ('agc','procesor'))
        for args in cases:
            with self.subTest(args=args):
                p=subprocess.run([sys.executable,'-u',str(fixture),*args],cwd=root,
                                 env=dict(os.environ,QT_QPA_PLATFORM='offscreen'),capture_output=True,text=True,
                                 errors='replace',timeout=42)
                self.assertEqual(p.returncode,0,p.stdout+'\n'+p.stderr)
                self.assertIn('PIPS-APP '+args[0],p.stdout)
                print(p.stdout.strip(),flush=True)
