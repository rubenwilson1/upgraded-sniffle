"""Run the opt-in Planner voice handoff lab on Windows, no delivery artifact."""
import os
from pathlib import Path
import subprocess
import sys
import unittest


@unittest.skipUnless(sys.platform=='win32' and os.environ.get('RUNNER_ENVIRONMENT')=='github-hosted',
                     'Disposable Windows CI only')
class ActualPlannerVoiceIngress(unittest.TestCase):
    def test_strict_native_cancellation(self):
        root=Path(__file__).resolve().parents[1]
        process=subprocess.run([sys.executable,'-m','unittest','native_audio.test_cycle_driver','-k','strict_ingress','-v'],
                               cwd=root,capture_output=True,text=True,errors='replace',timeout=20)
        self.assertEqual(process.returncode,0,process.stdout+'\n'+process.stderr)
        self.assertIn('test_strict_ingress_never_releases_after_reference_removal',process.stderr)
        self.assertIn('... ok',process.stderr)
        print(process.stderr.strip(),flush=True)

    def test_scheduler_and_pcm(self):
        root=Path(__file__).resolve().parents[1]
        script=root/'packaging'/'diagnostics'/'voice-planner-prepared-pcm.py'
        for case in ('baseline','prepared','priority','cancel','cancel-tail','excluded','expired','unready','m3u'):
            with self.subTest(case=case):
                p=subprocess.run([sys.executable,'-u',str(script),case],cwd=root,
                                 env=dict(os.environ,QT_QPA_PLATFORM='offscreen'),capture_output=True,text=True,
                                 errors='replace',timeout=35)
                self.assertEqual(p.returncode,0,p.stdout+'\n'+p.stderr)
                self.assertIn('PLANNER-GATE '+case,p.stdout)
                print(p.stdout.strip(),flush=True)
