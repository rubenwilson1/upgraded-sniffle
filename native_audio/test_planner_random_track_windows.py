"""Actual event editor and mixed PCM on Windows with a disposable profile."""
from pathlib import Path
import os
import subprocess
import sys
import unittest


class RandomTrackWindowsTest(unittest.TestCase):
    def test_real_dialog_and_mixed_pcm(self):
        root = Path(__file__).resolve().parents[1]
        result = subprocess.run([sys.executable, 'packaging/diagnostics/planner-random-pcm.py'], cwd=root,
                                capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=100,
                                env=dict(os.environ, PYTHONIOENCODING='utf-8'))
        print(result.stdout, end='')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
