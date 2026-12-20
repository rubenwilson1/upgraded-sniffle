"""Lab only: pair dense Options trials against 593 on the same Windows worker."""
import ast
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


@unittest.skipUnless(sys.platform=='win32' and os.environ.get('RUNNER_ENVIRONMENT')=='github-hosted',
                     'Disposable Windows CI only')
class ActualWindowsOptionsLatency(unittest.TestCase):
    def test_compare_with_shared_master_tap(self):
        root=Path(__file__).resolve().parents[1]
        script=root/'packaging'/'diagnostics'/'options-tray-593-pcm.py'
        with tempfile.TemporaryDirectory(prefix='srb-options-baseline-') as tmp:
            checkout=Path(tmp,'baseline')
            subprocess.run(['git','worktree','add','--detach',str(checkout),'d5f1ecbc16266d73c765f6766ec494bcc9503765'],cwd=root,check=True,timeout=30)
            try:
                for name in ('srb_audio.dll','libssl-3-x64.dll','libcrypto-3-x64.dll','ffmpeg.exe'):
                    src=root/name
                    if src.exists():shutil.copy2(src,checkout/name)
                for label,path in (('baseline',checkout),('candidate',root),('candidate',root),('baseline',checkout)):
                    with self.subTest(label=label):
                        r=subprocess.run([sys.executable,'-u',str(script),'opciones-densas','--procesor','--carga'],cwd=root,
                            env=dict(os.environ,QT_QPA_PLATFORM='windows',SRB_UI_FIXTURE_APP_ROOT=str(path)),
                            capture_output=True,text=True,errors='replace',timeout=60)
                        self.assertEqual(r.returncode,0,r.stdout+'\n'+r.stderr)
                        self.assertNotIn('Error calling Python override',r.stderr)
                        line=next(x for x in r.stdout.splitlines() if x.startswith('SRB-UI-PCM '))
                        result=ast.literal_eval(line.split(' ',2)[2])
                        self.assertIn('master',result)
                        self.assertGreater(result['phases']['dialog_ready_ms'],0)
                        print('SRB-OPTIONS-AB',label,r.stdout.strip(),flush=True)
                r=subprocess.run([sys.executable,'-m','unittest','native_audio.test_options_filler_deferred','-q'],cwd=root,
                                 env=dict(os.environ,QT_QPA_PLATFORM='windows'),capture_output=True,text=True,errors='replace',timeout=30)
                self.assertEqual(r.returncode,0,r.stdout+'\n'+r.stderr)
            finally:
                subprocess.run(['git','worktree','remove','--force',str(checkout)],cwd=root,check=True,timeout=25)
