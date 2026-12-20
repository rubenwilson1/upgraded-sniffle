"""Lab only: consumers in normal scheduling versus MMCSS while the pump stays MMCSS."""
import ast
import os
from pathlib import Path
import subprocess
import sys
import unittest


@unittest.skipUnless(sys.platform=='win32' and os.environ.get('RUNNER_ENVIRONMENT')=='github-hosted',
                     'Disposable Windows CI only')
class TestWindowsDrainPriorityComparison(unittest.TestCase):
    def test_compare_dense_options(self):
        root=Path(__file__).resolve().parents[1]
        script=root/'packaging'/'diagnostics'/'options-tray-593-pcm.py'
        for name,overrides in (('baseline',()),('drains',('--drains-mmcss',)),('drains',('--drains-mmcss',)),('baseline',())):
            with self.subTest(case=name):
                r=subprocess.run([sys.executable,'-u',str(script),'opciones-densas','--procesor','--carga','--mmcss',*overrides],cwd=root,
                                 env=dict(os.environ,QT_QPA_PLATFORM='windows'),capture_output=True,text=True,errors='replace',timeout=60)
                self.assertEqual(r.returncode,0,r.stdout+'\n'+r.stderr)
                line=next(row for row in r.stdout.splitlines() if row.startswith('SRB-UI-PCM '))
                result=ast.literal_eval(line.split(' ',2)[2]);self.assertEqual(result['event_timing']['mmcss_status'],1,line)
                if overrides:
                    self.assertTrue(all(result['drain_registrations'].get(k) for k in (
                        '_encoder_drain_loop','_recording_drain_loop','_physical_output_loop','server_fixture')),line)
                print('SRB-DRAIN-AB',name,line,flush=True)
