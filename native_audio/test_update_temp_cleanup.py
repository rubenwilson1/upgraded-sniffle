import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from update_cleanup import cleanup_download, owned_update_file, windows_update_script


class UpdateCleanupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.folder = self.root / 'RadioBroadcasterUpdate-a1b2c3d4'
        self.folder.mkdir()
        self.file = self.folder / 'ServiciosRadioBroadcaster_Setup_DEV.exe'
        self.file.write_bytes(b'fixture')

    def test_exact_purpose_temp_file_and_empty_container(self):
        self.assertTrue(cleanup_download(str(self.file), self.root))
        self.assertFalse(self.folder.exists())

    def test_does_not_sweep_sibling_or_other_content(self):
        other = self.folder / 'profile.preupdate.bak'
        other.write_bytes(b'stays')
        sibling = self.root / 'ServiciosRadioBroadcaster_Setup_DEV.exe'
        sibling.write_bytes(b'stays')
        self.assertFalse(owned_update_file(str(sibling), self.root))
        self.assertFalse(cleanup_download(str(sibling), self.root))
        cleanup_download(str(self.file), self.root)
        self.assertFalse(self.file.exists())
        self.assertEqual(other.read_bytes(), b'stays')
        self.assertEqual(sibling.read_bytes(), b'stays')

    def test_spaces_and_apostrophes_and_non_recursive_deletion(self):
        script = windows_update_script(str(self.file), r"C:\User's Space\Broadcaster", 1234, self.root)
        self.assertIn('Wait-Process -Id 1234', script)
        self.assertIn('"/DIR=C:\\User\'\'s Space\\Broadcaster"', script)
        self.assertIn('$setup.WaitForExit()', script)
        self.assertNotIn('-Recurse', script)
        self.assertNotIn(' -Wait -ErrorAction', script)  # not the process tree with the relaunched app

    @unittest.skipUnless(sys.platform == 'win32', 'Windows PowerShell runner')
    def test_generated_windows_script_waits_and_cleans_after_success_and_failure(self):
        for reason in ('success', 'launch failure'):
            with self.subTest(reason=reason):
                self.file.write_bytes(b'fixture') if self.folder.exists() else None
                if not self.folder.exists():
                    self.folder.mkdir()
                    self.file.write_bytes(b'fixture')
                proxy = """function Wait-Process { param($Id, $ErrorAction) }
function Start-Process { param($FilePath, $ArgumentList, [switch]$PassThru, $ErrorAction)
    if (!(Test-Path -LiteralPath $FilePath)) { throw 'installer deleted too soon' }
    if (!$PassThru -or $ArgumentList -notmatch '/RELANZAR') { throw 'invalid invocation' }
"""
                if reason == 'launch failure':
                    proxy += "    throw 'fixture launch failure'\n}\n"
                else:
                    proxy += """    $p = [pscustomobject]@{file=$FilePath}
    $p | Add-Member ScriptMethod WaitForExit {
        if (!(Test-Path -LiteralPath $this.file)) { throw 'installer deleted too soon' }
        Write-Host 'wait completed'
    }
    return $p
}
"""
                script = proxy + windows_update_script(str(self.file), str(self.root), os.getpid(), self.root)
                result = subprocess.run(['powershell', '-NoProfile', '-NonInteractive', '-Command', script],
                                        capture_output=True, text=True, timeout=15)
                if reason == 'success':
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn('wait completed', result.stdout)
                else:
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn('fixture launch failure', result.stderr)
                self.assertFalse(self.folder.exists())
