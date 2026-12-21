"""Run the installed-bound code with a disposable CPU and audio fixture."""
import ast
import os
from pathlib import Path
import subprocess
import sys
import unittest


@unittest.skipUnless(sys.platform=='win32' and os.environ.get('RUNNER_ENVIRONMENT')=='github-hosted',
                     'Disposable Windows CI only')
class TestPublishedPathMultimediaPriority(unittest.TestCase):
    def test_external_cpu_and_tray_with_configured_priority(self):
        root=Path(__file__).resolve().parents[1]
        script=root/'packaging'/'diagnostics'/'mmcss-release-pcm.py'
        for args in (('carga-cpu','--procesor','--mmcss'),('bandeja','--procesor','--carga','--mmcss')):
            with self.subTest(case=args):
                r=subprocess.run([sys.executable,'-u',str(script),*args],cwd=root,env=dict(os.environ,QT_QPA_PLATFORM='windows'),
                                 capture_output=True,text=True,errors='replace',timeout=60)
                self.assertEqual(r.returncode,0,r.stdout+'\n'+r.stderr)
                self.assertNotIn('Error calling Python override',r.stderr)
                line=next(row for row in r.stdout.splitlines() if row.startswith('SRB-UI-PCM '))
                result=ast.literal_eval(line.split(' ',2)[2])
                self.assertEqual(result['mmcss_state'],1,line)
                self.assertTrue(result['pump_continuous'],line)
                for name,v in result['outputs'].items():
                    self.assertEqual(v['silence_at_ms'],[],(name,line))
                    self.assertEqual(v['phase_discontinuities'],[0,0],(name,line))
                print('SRB-RELEASE-MMCSS',r.stdout.strip(),flush=True)
