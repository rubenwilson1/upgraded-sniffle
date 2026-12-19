"""Enlatados diagnostic branch only: targeted verification in the isolated Windows queue."""
import subprocess
import sys
import unittest

from native_audio.test_enlatados_pcm import ProgramasEnlatadosWindows  # noqa: F401


class FolderIdentity(unittest.TestCase):
    def test_rename_and_transient_absence(self):
        result = subprocess.run([sys.executable, '-m', 'unittest', 'discover', '-s', 'tests',
                                 '-p', 'test_enlatados_folder_state.py', '-v'],
                                capture_output=True, text=True, errors='replace', timeout=20)
        self.assertEqual(result.returncode,0,result.stdout + result.stderr)
        print(result.stdout + result.stderr,flush=True)
