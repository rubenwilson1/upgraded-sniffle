"""Disposable validation of the user-facing PowerShell line. No FTP or studio actions."""
import os
from pathlib import Path
import subprocess
import sys
import unittest


@unittest.skipUnless(sys.platform=='win32' and os.environ.get('RUNNER_ENVIRONMENT')=='github-hosted','Hosted Windows only')
class TestProcessorSettingsCopy(unittest.TestCase):
    def test_executable_oneline(self):
        root=Path(__file__).resolve().parents[1]
        d=root/'packaging'/'diagnostics'
        p=subprocess.run(['powershell.exe','-NoProfile','-STA','-File',str(d/'check-peak-copy-windows.ps1'),
                          '-CopyLine',str(d/'copy-processor-peak-settings.ps1')],cwd=root,text=True,errors='replace',
                         capture_output=True,timeout=65)
        self.assertEqual(p.returncode,0,p.stdout+'\n'+p.stderr)
        self.assertIn('SRB-PEAK-COPY-PASS',p.stdout)
        print(p.stdout.strip(),flush=True)
