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
PROMO = r'''
import random, runpy, sys
from pathlib import Path
script = Path('packaging/diagnostics/promos-lab.py').resolve()
sys.path.insert(0, str(script.parent))
import pcm_handoff_fit as fit
import promos
reverse = sys.argv[1] == 'reverse'
random.seed(0)
# Both valid shuffle permutations, without changing the production source.
def folder_order(rows):
    rows.sort(reverse=reverse, key=lambda value: Path(value).name)
    assert [Path(value).name for value in rows] == (['b.wav', 'a.wav'] if reverse else ['a.wav', 'b.wav']), rows
promos.select_tanda.__kwdefaults__['randomize'] = folder_order
original = fit.verified_disjoint_handoff
def verify(pcm, rate, frequencies, outgoing, incoming, window):
    assert frequencies == ((787, 521) if reverse else (521, 787)), frequencies
    result = original(pcm, rate, frequencies, outgoing, incoming, window)
    print('ORDERED PCM', frequencies, result, fit.handoff_fit(pcm, rate, frequencies, outgoing, incoming, window), flush=True)
    return result
fit.verified_disjoint_handoff = verify
sys.argv = [str(script), 'carpeta']
runpy.run_path(str(script), run_name='__main__')
'''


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
                                'packaging/diagnostics/latency-playlist-pcm.py', 'promos.py',
                                'native_audio/test_live_transition_pcm.py'], cwd=ROOT, check=True)
                common = ['principal', '--duration', '8', '--out', '1', '--overlap', '1',
                          '--folder-type', 'Indicativo', '--folder-subdir', '--global-five']
                trials = {'promo-forward': ['-c', PROMO, 'forward'],
                          'promo-reverse': ['-c', PROMO, 'reverse'],
                          'lead-unmarked': ['packaging/diagnostics/latency-playlist-pcm.py', *common,
                                            '--expect-unmarked-lead', '1', '--emit-json']}
                for idx in range(8):
                    for case, args in trials.items():
                        for version in (('683', '684') if idx % 2 == 0 else ('684', '683')):
                            env = dict(os.environ, QT_QPA_PLATFORM='offscreen', PYTHONUTF8='1')
                            result = subprocess.run([sys.executable, '-u', *args], cwd=worktrees[version], env=env,
                                                    capture_output=True, text=True, errors='replace', timeout=55)
                            item = dict(version=version, cycle=idx+1, case=case, status=result.returncode)
                            summary.append(item)
                            print('TRIAL', json.dumps(item), flush=True)
                            print(result.stdout, result.stderr, flush=True)
                print('PAIRED RESULT', json.dumps(summary), flush=True)
                self.assertTrue(all(item['status'] == 0 for item in summary), summary)
            finally:
                for path in worktrees.values():
                    subprocess.run(['git', 'worktree', 'remove', '--force', str(path)], cwd=ROOT, check=True)
