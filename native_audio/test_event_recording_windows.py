"""Windows NVDA process, captured speech log, and keyboard through ordinary Options modal."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
DIAG=ROOT/'packaging'/'diagnostics'
sys.path.insert(0,str(DIAG))
from nvda_speech_lab import SpeechLab

class OptionsNvdaWindows(unittest.TestCase):
    def test_reference_and_candidate(self):
        self.assertEqual(sys.platform,'win32')
        self.assertEqual(os.environ.get('RUNNER_ENVIRONMENT'),'github-hosted')
        subprocess.run([sys.executable,'-m','pip','install','--quiet','uiautomation'],check=True,timeout=60)
        lab=SpeechLab()
        failures=[]
        try:
            with tempfile.TemporaryDirectory(prefix='srb-nvda-compare-',ignore_cleanup_errors=True) as tmp:
                for role,revision in [('base','0b8949fb0167992bb5b821650fa8d9c30930d2f2'),
                                      ('candidate','d49db43c8cd3adfeb2f992f4a1ae986b2b9d7cd4')]:
                    path=Path(tmp)/role
                    subprocess.run(['git','worktree','add','--detach',str(path),revision],cwd=ROOT,check=True)
                    try:
                        self.assertEqual(subprocess.check_output(['git','rev-parse','HEAD'],cwd=path,text=True).strip(),revision)
                        for asset in ('srb_audio.dll','libssl-3-x64.dll','libcrypto-3-x64.dll','ffmpeg.exe'):
                            shutil.copy2(ROOT/asset,path/asset)
                        self.assertIsNone(lab.worker.poll())
                        print('NVDA-OPTIONS-CASE',role,revision,flush=True)
                        env=dict(os.environ,PYTHONUTF8='1',QT_QPA_PLATFORM='windows')
                        result=subprocess.run([sys.executable,'-u',str(DIAG/'options-nvda-windows.py'),str(path),str(lab.log)],
                                              cwd=path,env=env,timeout=95)
                        if result.returncode:failures.append((role,result.returncode))
                    finally:
                        subprocess.run(['git','worktree','remove','--force',str(path)],cwd=ROOT,check=True)
                self.assertEqual(failures,[])
        finally:
            if failures:
                print('NVDA-LOG-TAIL',repr(lab.log.read_text(encoding='utf-8',errors='replace').splitlines()[-24:]),flush=True)
            if lab.worker.poll() is None:
                lab.worker.terminate();lab.worker.wait(timeout=8)
