"""Lab only: packaged startup and visible Options/tray during actual PCM."""
import os
from pathlib import Path
import subprocess
import sys
import unittest


@unittest.skipUnless(sys.platform=='win32' and os.environ.get('RUNNER_ENVIRONMENT')=='github-hosted',
                     'Disposable Windows CI only')
class ActualWindowsStartAndUiAudio(unittest.TestCase):
    def test_start_exact_published_installer(self):
        root=Path(__file__).resolve().parents[1]
        script=root/'packaging'/'diagnostics'/'startup-593-benchmark.ps1'
        result=subprocess.run(['pwsh','-NoProfile','-File',str(script)],cwd=root,
                              env=dict(os.environ,QT_QPA_PLATFORM='windows'),capture_output=True,text=True,
                              errors='replace',timeout=275)
        self.assertEqual(result.returncode,0,result.stdout+'\n'+result.stderr)
        self.assertEqual(result.stdout.count('SRB-STARTUP '),3,result.stdout)
        print(result.stdout.strip(),flush=True)

    def test_options_and_native_tray_audio(self):
        root=Path(__file__).resolve().parents[1]
        script=root/'packaging'/'diagnostics'/'options-tray-593-pcm.py'
        for case in ('reposo','opciones','bandeja','opciones-densas'):
            with self.subTest(case=case):
                r=subprocess.run([sys.executable,'-u',str(script),case],cwd=root,
                                 env=dict(os.environ,QT_QPA_PLATFORM='windows'),capture_output=True,text=True,
                                 errors='replace',timeout=40)
                self.assertEqual(r.returncode,0,r.stdout+'\n'+r.stderr)
                self.assertIn('SRB-UI-PCM '+case,r.stdout)
                print(r.stdout.strip(),flush=True)
