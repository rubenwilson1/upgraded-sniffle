"""Windows-only UI benchmark on exact 683, with no installed profile or destinations."""
import ast
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
SOURCE='bc60e0f58fe59de3349e273c5ae5ca2080a9f172'


class UIWindowsPCM(unittest.TestCase):
    def test_exact_683(self):
        self.assertEqual(sys.platform,'win32')
        self.assertEqual(os.environ.get('RUNNER_ENVIRONMENT'),'github-hosted')
        with tempfile.TemporaryDirectory(prefix='srb-683-window-proof-') as tmp:
            path=Path(tmp)/'683'
            subprocess.run(['git','worktree','add','--detach',str(path),SOURCE],cwd=ROOT,check=True)
            try:
                self.assertEqual(subprocess.check_output(['git','rev-parse','HEAD'],cwd=path,text=True).strip(),SOURCE)
                for asset in ('srb_audio.dll','libssl-3-x64.dll','libcrypto-3-x64.dll','ffmpeg.exe'):
                    shutil.copy2(ROOT/asset,path/asset)
                monitor_build=Path(tmp)/'monitor-build'
                monitor_source=ROOT/'packaging/diagnostics/monitor_clock'
                subprocess.run(['cmake','-S',str(monitor_source),'-B',str(monitor_build),'-A','x64'],check=True,timeout=45)
                subprocess.run(['cmake','--build',str(monitor_build),'--config','Release'],check=True,timeout=60)
                lab_dll=monitor_build/'Release'/'srb_lab_monitor.dll'
                self.assertTrue(lab_dll.is_file(),lab_dll)
                env=dict(os.environ,PYTHONUTF8='1',QT_QPA_PLATFORM='windows',SRB_NATIVE_MONITOR_LAB=str(lab_dll))
                # Only Options/idle here. The Windows minimize/restore result belongs to the earlier benchmark.
                probe=ROOT/'packaging/diagnostics/683-window-pcm-audit.py'
                cases=[('idle-pressure-native','reposo',('--carga','--procesor','--native-monitor')),
                       ('dense-unloaded-native','opciones-densas',('--procesor','--trace-options','--native-monitor'))]
                for index in range(3):
                    choices=('yield-python','none-native','yield-native')
                    for mode in choices[index:]+choices[:index]:
                        kind,route=mode.split('-')
                        extra=('--native-monitor',) if route=='native' else ()
                        cases.append((f'dense-pressure-{mode}-{index+1}','opciones-densas',
                                      ('--carga','--procesor','--trace-options','--options-checkpoint',kind,*extra)))
                results=[]
                for label,case,opts in cases:
                    with self.subTest(group=label,case=case):
                        args=[sys.executable,'-u',str(probe),case,'--product-root',str(path),'--mmcss','--dense-list',*opts]
                        run=subprocess.run(args,cwd=path,env=env,capture_output=True,encoding='utf8',errors='replace',timeout=40)
                        print('WINDOW-RAW',label,case,run.returncode,run.stdout,run.stderr,flush=True)
                        self.assertEqual(run.returncode,0,run.stdout+run.stderr)
                        val=next(x for x in run.stdout.splitlines() if x.startswith('SRB-UI-PCM '))
                        row=dict(group=label,case=case,**ast.literal_eval(val.split(' ',2)[2]))
                        results.append(row)
                        print('WINDOW-CASE',json.dumps(row),flush=True)
                print('WINDOW-RESULT',json.dumps(results),flush=True)
                self.assertEqual(len(results),len(cases))
                candidates=[row['phases']['widget_signature'] for row in results if row['case']=='opciones-densas']
                self.assertTrue(candidates and all(x==candidates[0] for x in candidates),candidates)
            finally:
                subprocess.run(['git','worktree','remove','--force',str(path)],cwd=ROOT,check=True)
