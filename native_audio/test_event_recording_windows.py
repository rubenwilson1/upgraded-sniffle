"""Isolated CI branch: compare unchanged audio tests on two exact product commits."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BASE = 'bc60e0f58fe59de3349e273c5ae5ca2080a9f172'
CANDIDATE = '81a15010d0b1d0053b157fa54b1a0ed56ffc741e'


class PairedWindowsPCM(unittest.TestCase):
    def test_exact_product_commits(self):
        self.assertEqual(sys.platform, 'win32')
        self.assertEqual(os.environ.get('RUNNER_ENVIRONMENT'), 'github-hosted')
        with tempfile.TemporaryDirectory(prefix='srb-paired-pcm-') as tmp:
            root = Path(tmp)
            worktrees = {}
            summary = []
            try:
                for version, sha in [('683', BASE), ('684', CANDIDATE)]:
                    path = root / version
                    subprocess.run(['git', 'worktree', 'add', '--detach', str(path), sha], cwd=ROOT, check=True)
                    worktrees[version] = path
                    actual = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=path, text=True).strip()
                    self.assertEqual(actual, sha)
                    for asset in ('srb_audio.dll', 'libssl-3-x64.dll', 'libcrypto-3-x64.dll', 'ffmpeg.exe'):
                        shutil.copy2(ROOT / asset, path / asset)
                subprocess.run(['git', 'diff', '--exit-code', BASE, CANDIDATE, '--',
                                'native_audio/src', 'native_audio/CMakeLists.txt',
                                'packaging/diagnostics/promos-lab.py', 'packaging/diagnostics/pcm_handoff_fit.py',
                                'packaging/diagnostics/latency-event-bridges.py',
                                'packaging/diagnostics/voice_handoff_trace.py', 'native_audio/test_event_recording_windows.py'], cwd=ROOT, check=True)
                target = 'packaging/diagnostics/latency-event-bridges.py'
                for idx in range(16):
                    for version in (('683', '684') if idx % 2 == 0 else ('684', '683')):
                        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', PYTHONUTF8='1',
                                   SRB_FIXTURE_LONG_RETURN='1', SRB_FIXTURE_HOUR_BLEND='.35',
                                   SRB_HOUR_EXPECT_LEAD='.35', SRB_FIXTURE_BULLETIN='1')
                        result = subprocess.run([sys.executable, '-u', target, 'hora', '0'],
                                                cwd=worktrees[version], env=env, capture_output=True,
                                                text=True, errors='replace', timeout=160)
                        item = dict(version=version, cycle=idx+1, case='hourly-bulletin-350-ms', status=result.returncode)
                        summary.append(item)
                        print('TRIAL', json.dumps(item), flush=True)
                        print(result.stdout, result.stderr, flush=True)
                print('PAIRED RESULT', json.dumps(summary), flush=True)
                self.assertTrue(all(item['status'] == 0 for item in summary), summary)
            finally:
                for path in worktrees.values():
                    subprocess.run(['git', 'worktree', 'remove', '--force', str(path)], cwd=ROOT, check=True)
