"""Lab only: audio on multiple outputs sharing the same loaded scheduler."""
import os
from pathlib import Path
import subprocess
import sys
import unittest


@unittest.skipUnless(sys.platform=='win32' and os.environ.get('RUNNER_ENVIRONMENT')=='github-hosted',
                     'Disposable Windows CI only')
class ActualWindowsMultiOutputPressure(unittest.TestCase):
    def test_options_tray_and_external_cpu(self):
        root=Path(__file__).resolve().parents[1]
        script=root/'packaging'/'diagnostics'/'options-tray-593-pcm.py'
        matrix=(('reposo',),('carga-cpu',),('carga-cpu','--procesor'),
                ('opciones',),('bandeja',),('opciones-densas','--procesor','--carga'),
                ('bandeja','--procesor','--carga'),('control-qt','--procesor'),
                ('control-python',),('control-python','--procesor'))
        for case in matrix:
            with self.subTest(case=case):
                r=subprocess.run([sys.executable,'-u',str(script),*case],cwd=root,
                                 env=dict(os.environ,QT_QPA_PLATFORM='windows'),capture_output=True,text=True,
                                 errors='replace',timeout=60)
                self.assertEqual(r.returncode,0,r.stdout+'\n'+r.stderr)
                self.assertNotIn('Error calling Python override',r.stderr)
                self.assertIn('SRB-UI-PCM '+case[0],r.stdout)
                print(r.stdout.strip(),flush=True)
