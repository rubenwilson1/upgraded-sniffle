"""Replay the real automatic hourly route with fixed synthetic times and audio."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

@unittest.skipUnless(sys.platform=='win32' and os.environ.get('RUNNER_ENVIRONMENT')=='github-hosted' and os.environ.get('GITHUB_REF_NAME')=='ensayo-locucion-12-24', 'disposable Windows diagnostic only')
class HourlyWindows(unittest.TestCase):
    def test_both_formats(self):
        root=Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory(prefix='srb-hourly-format-') as tmp:
            profile=Path(tmp)/'profile';profile.mkdir()
            venv=Path(tmp)/'venv'
            subprocess.run([sys.executable,'-m','venv',str(venv)],check=True,timeout=80)
            python=str(venv/'Scripts/python.exe')
            subprocess.run([python,'-m','pip','install','-r','requirements.txt'],cwd=root,check=True,timeout=160)
            env=dict(os.environ,QT_QPA_PLATFORM='offscreen',PYTHONUTF8='1',LOCALAPPDATA=str(profile),APPDATA=str(profile))
            proc=subprocess.run([python,str(root/'packaging/diagnostics/hourly-format-audio.py'),'--profile','synthetic-hourly'],cwd=tmp,env=env,capture_output=True,text=True,timeout=70)
            print(proc.stdout,flush=True)
            self.assertEqual(proc.returncode,0,proc.stderr)
