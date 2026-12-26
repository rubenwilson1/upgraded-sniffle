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
                env=dict(os.environ,PYTHONUTF8='1',QT_QPA_PLATFORM='windows')
                lifetime=subprocess.run([sys.executable,'-u','packaging/diagnostics/settings-dialog-lifetime.py'],
                                        cwd=path,env=env,capture_output=True,encoding='utf8',errors='replace',timeout=40)
                print('LIFETIME',lifetime.stdout,lifetime.stderr,flush=True)
                self.assertEqual(lifetime.returncode,0,lifetime.stdout+lifetime.stderr)
                self.assertIn('PASS Planificador: una ventana reutilizada, editores liberados',lifetime.stdout)
                probe=ROOT/'packaging/diagnostics/683-window-pcm-audit.py'
                cases=[('normal',x) for x in ('reposo','opciones','minimizar','bandeja','minimizar-barra')]
                cases += [('pressure',x) for x in ('reposo','opciones-densas','minimizar','bandeja-max','minimizar-barra')]
                cases.append(('calibration','control-python'))
                results=[]
                for label,case in cases:
                    with self.subTest(group=label,case=case):
                        args=[sys.executable,'-u',str(probe),case,'--product-root',str(path),'--procesor','--mmcss','--dense-list','--restore-method','action']
                        if label=='pressure': args.append('--carga')
                        run=subprocess.run(args,cwd=path,env=env,capture_output=True,encoding='utf8',errors='replace',timeout=40)
                        print('WINDOW-RAW',label,case,run.returncode,run.stdout,run.stderr,flush=True)
                        self.assertEqual(run.returncode,0,run.stdout+run.stderr)
                        val=next(x for x in run.stdout.splitlines() if x.startswith('SRB-UI-PCM '))
                        row=dict(group=label,case=case,**ast.literal_eval(val.split(' ',2)[2]))
                        results.append(row)
                        print('WINDOW-CASE',json.dumps(row),flush=True)
                print('WINDOW-RESULT',json.dumps(results),flush=True)
                self.assertEqual(len(results),len(cases))
            finally:
                subprocess.run(['git','worktree','remove','--force',str(path)],cwd=ROOT,check=True)
