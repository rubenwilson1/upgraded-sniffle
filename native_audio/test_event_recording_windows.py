"""Lab only: Windows scheduler timing and normal-versus-MMCSS Audio comparison."""
import ast
import os
from pathlib import Path
import subprocess
import sys
import unittest


@unittest.skipUnless(sys.platform=='win32' and os.environ.get('RUNNER_ENVIRONMENT')=='github-hosted',
                     'Disposable Windows CI only')
class ActualWindowsPumpDeadlines(unittest.TestCase):
    def test_compare_priority_not_realtime(self):
        root=Path(__file__).resolve().parents[1]
        script=root/'packaging'/'diagnostics'/'options-tray-593-pcm.py'
        matrix=(('carga-cpu','--procesor'),('carga-cpu','--procesor','--mmcss'),
                ('carga-cpu','--procesor','--mmcss'),('carga-cpu','--procesor'),
                ('opciones-densas','--procesor','--carga'),('opciones-densas','--procesor','--carga','--mmcss'),
                ('bandeja','--procesor','--carga'),('bandeja','--procesor','--carga','--mmcss'),
                ('control-python','--procesor','--mmcss'))
        active=[]
        for case in matrix:
            with self.subTest(case=case):
                r=subprocess.run([sys.executable,'-u',str(script),*case],cwd=root,
                                 env=dict(os.environ,QT_QPA_PLATFORM='windows'),capture_output=True,text=True,
                                 errors='replace',timeout=60)
                self.assertEqual(r.returncode,0,r.stdout+'\n'+r.stderr)
                self.assertNotIn('Error calling Python override',r.stderr)
                line=next(x for x in r.stdout.splitlines() if x.startswith('SRB-UI-PCM '))
                result=ast.literal_eval(line.split(' ',2)[2]);event=result['event_timing']
                self.assertGreater(event['cycles'],0,line)
                if '--mmcss' in case:active.append(event['mmcss_status'])
                if case[0]=='control-python':
                    self.assertGreater(event['missed_cycle_deadline'],0,line)
                    self.assertTrue(all(o['late_intervals']>0 for o in result['outputs'].values()),line)
                print(r.stdout.strip(),flush=True)
        self.assertTrue(all(active),'MMCSS status missing')
        print('SRB-MM-CSS-STATUS (1=registered, 2=unavailable)',active,flush=True)
