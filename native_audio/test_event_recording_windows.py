"""Repeat the unchanged Presenter boundary proof on both exact revisions."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BASE = 'fcc6b77da8c266dda504d7f56eac49fd1f0bfaae'


class ComparePresenterBoundary(unittest.TestCase):
    def test_exact_base_and_cartucheras(self):
        rel = Path('packaging') / 'diagnostics' / 'presenter-pause-return-pcm.py'
        with tempfile.TemporaryDirectory(prefix='srb-m3u-ab-') as parent:
            base = Path(parent) / 'base'
            subprocess.run(['git', 'worktree', 'add', '--detach', str(base), BASE], cwd=ROOT, check=True)
            try:
                for name in ('ffmpeg.exe','srb_audio.dll','libssl-3-x64.dll','libcrypto-3-x64.dll'):
                    shutil.copy2(ROOT / name, base / name)
                self.assertEqual((ROOT / rel).read_bytes(), (base / rel).read_bytes())
                for attempt in range(1, 5):
                    for label, source in (('675',base),('cartucheras',ROOT)):
                        with self.subTest(attempt=attempt, source=label):
                            p = subprocess.run([sys.executable, '-u', str(source / rel), '--m3u'],
                                cwd=source, env=dict(os.environ, PYTHONUTF8='1', QT_QPA_PLATFORM='offscreen'),
                                encoding='utf-8', errors='replace', capture_output=True, timeout=43)
                            log = p.stdout + p.stderr
                            print('M3U-AB', label, attempt, p.returncode, log, flush=True)
                            self.assertEqual(p.returncode, 0, log)
                            self.assertIn('PASS M3U pause return without overlap', log)
            finally:
                subprocess.run(['git','worktree','remove','--force',str(base)],cwd=ROOT,check=True)
