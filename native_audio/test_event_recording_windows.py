"""Isolated CI branch: calibrate audio dispatch timings on two exact product commits."""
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
                probe = ROOT / 'packaging/diagnostics/hourly-dispatch-phase-probe.py'
                modes = ('observe', 'log-lock', 'remote-cancel')
                for idx, mode in enumerate(modes):
                    for version in (('683', '684') if idx % 2 == 0 else ('684', '683')):
                        env = dict(os.environ, PYTHONUTF8='1')
                        result = subprocess.run([sys.executable, '-u', str(probe), mode],
                                                cwd=worktrees[version], env=env, capture_output=True,
                                                text=True, errors='replace', timeout=55)
                        log = result.stdout+'\n'+result.stderr
                        print(log, flush=True)
                        phases = [json.loads(row.split('PHASE-EVIDENCE ', 1)[1]) for row in log.splitlines()
                                  if row.startswith('PHASE-EVIDENCE ')]
                        traces = [json.loads(row.split('HANDOFF-DIAG ', 1)[1]) for row in log.splitlines()
                                  if row.startswith('HANDOFF-DIAG ')]
                        with self.subTest(version=version, mode=mode, trial=idx + 1):
                            self.assertEqual(len(phases), 1, log)
                            self.assertEqual(len(traces), 1, log)
                            details, trace = phases[0], traces[0]
                            times = {x[1]: x[0] for x in trace['events'] if x[1] in ('queue.execute', 'action.execute')}
                            self.assertEqual(set(times), {'queue.execute', 'action.execute'}, times)
                            interval = round(times['action.execute'] - times['queue.execute'], 2)
                            target_phase = 'log-handler-acquire' if mode == 'log-lock' else mode
                            witness = [x for x in details['phases'] if x['label'] == target_phase and x['wall_ms'] >= 800]
                            sample_count = sum(target_phase in x['phase'] for x in details['samples'])
                            item = dict(version=version, trial=idx+1, mode=mode, exit=result.returncode,
                                        dispatch_to_action_ms=interval, gap_ms=trace['gap_pcm_ms'],
                                        witness=witness, sampled_target=sample_count)
                            summary.append(item)
                            print('PHASE-TRIAL', json.dumps(item), flush=True)
                            self.assertTrue({'log-request','remote-cancel','log-execute','action-total'} <=
                                            {x['label'] for x in details['phases']}, details)
                            if mode == 'observe':
                                self.assertFalse(details['injected'], details)
                            else:
                                self.assertTrue(details['injected'], details)
                                self.assertEqual(len(witness), 1, details)
                                self.assertGreaterEqual(sample_count, 2, details)
                                if mode == 'log-lock':
                                    self.assertTrue(any(any(fn == 'acquire' for _, fn, _ in x['stack'])
                                                        for x in details['samples']), details)
                                self.assertGreaterEqual(witness[0]['wall_ms'], 800, witness)
                                self.assertLess(witness[0]['thread_cpu_ms'], 200, witness)
                                self.assertGreaterEqual(interval, 800, item)
                                self.assertGreater(trace['gap_pcm_ms'], 0, item)
                                self.assertNotEqual(result.returncode, 0, item)
                                self.assertIn('assert abs(nominal[0]+expected_ms)<=20', log)
                print('PHASE-RESULT', json.dumps(summary), flush=True)
                self.assertEqual(len(summary), len(modes)*2, summary)
                self.assertTrue(all(item['exit'] == 0 for item in summary if item['mode'] == 'observe'), summary)
            finally:
                for path in worktrees.values():
                    subprocess.run(['git', 'worktree', 'remove', '--force', str(path)], cwd=ROOT, check=True)
