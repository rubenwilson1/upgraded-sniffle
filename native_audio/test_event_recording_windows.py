"""Instrumented destination queues against otherwise exact 683, GitHub Windows only."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import statistics
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SOURCE = '0b8949fb0167992bb5b821650fa8d9c30930d2f2'
CANDIDATE = 'd49db43c8cd3adfeb2f992f4a1ae986b2b9d7cd4'


class UIWindowsQueueTrace(unittest.TestCase):
    def test_exact_686(self):
        self.assertEqual(sys.platform, 'win32')
        self.assertEqual(os.environ.get('RUNNER_ENVIRONMENT'), 'github-hosted')
        modified_native = subprocess.check_output(
            ['git', 'diff', '--name-only', SOURCE, 'HEAD', '--', 'native_audio',
             ':!native_audio/test_event_recording_windows.py'], cwd=ROOT, text=True).splitlines()
        self.assertEqual(modified_native, ['native_audio/mixer.cpp'])
        with tempfile.TemporaryDirectory(prefix='srb-686-queue-ab-') as tmp:
            paths = {role:Path(tmp)/role for role in ('base','candidate')}
            for role,revision in [('base',SOURCE),('candidate',CANDIDATE)]:
                subprocess.run(['git','worktree','add','--detach',str(paths[role]),revision],cwd=ROOT,check=True)
            try:
                for role,revision in [('base',SOURCE),('candidate',CANDIDATE)]:
                    path=paths[role]
                    self.assertEqual(subprocess.check_output(['git','rev-parse','HEAD'],cwd=path,text=True).strip(),revision)
                    for asset in ('srb_audio.dll','libssl-3-x64.dll','libcrypto-3-x64.dll','ffmpeg.exe'):
                        shutil.copy2(ROOT/asset,path/asset)
                env = dict(os.environ, PYTHONUTF8='1', QT_QPA_PLATFORM='windows')
                probe = ROOT / 'packaging/diagnostics/683-window-pcm-audit.py'
                pressure = ['--carga']
                cases = [('idle-loaded-base','base','reposo',[*pressure,'--mmcss']),
                         ('idle-loaded-candidate','candidate','reposo',[*pressure,'--mmcss','--observe-product-priority']),
                         ('candidate-opt-out','candidate','reposo',['--observe-product-priority'])]
                for i in range(1,6):
                    for mode in (('base','candidate') if i%2 else ('candidate','base')):
                        opts=[*pressure,'--trace-options','--mmcss']
                        if mode=='candidate':opts.append('--observe-product-priority')
                        if i in (1,5):opts.append('--verify-access')
                        cases.append((f'dense-{mode}-{i}',mode,'opciones-densas',opts))
                rows = []
                access = {}
                by_label={}
                for label, role, case, opts in cases:
                    with self.subTest(label=label):
                        path=paths[role]
                        cmd = [sys.executable, '-u', str(probe), case, '--product-root', str(path),
                               '--procesor', '--dense-list', '--queue-trace', *opts]
                        p = subprocess.run(cmd, cwd=path, env=env, capture_output=True,
                                           encoding='utf8', errors='replace', timeout=40)
                        print('QUEUE CASE', label, p.returncode, flush=True)
                        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
                        traces = {}
                        row = None
                        for line in p.stdout.splitlines():
                            if line.startswith('SRB-QUEUE-TRACE '):
                                _, _, route, payload = line.split(' ', 3)
                                traces[route] = json.loads(payload)
                                print('QUEUE-RAW', label, route, payload, flush=True)
                            if line.startswith('SRB-OPTIONS-ACCESS '):
                                access[label] = json.loads(line.split(' ', 1)[1])
                                print('QUEUE-ACCESS', label, json.dumps(access[label]), flush=True)
                            if line.startswith('SRB-UI-PCM '):
                                row = json.loads(line.split(' ', 2)[2])
                        self.assertEqual(set(traces), {'encoder', 'grabador', 'server'})
                        self.assertIsNotNone(row)
                        print('QUEUE-UI', label, json.dumps(row), flush=True)
                        rows.append(row)
                        by_label[label]=row,traces
                self.assertEqual(len(rows), len(cases))
                options = [row['phases']['widget_signature'] for row in rows if 'widget_signature' in row['phases']]
                self.assertEqual(len(options), 10)
                self.assertTrue(all(v == options[0] for v in options))
                for i in (1,5):
                    self.assertEqual(access[f'dense-base-{i}'],access[f'dense-candidate-{i}'])
                def cuts(label):
                    row,traces=by_label[label]
                    return {name:dict(cuts=sum(row['outputs'][name]['phase_discontinuities']),
                                      silence=len(row['outputs'][name]['silence_at_ms']),
                                      evictions=sum(bool(e[3]) for e in trace['events'] if 0<=e[0]<=trace['gesture_end_ms']+450))
                            for name,trace in traces.items()}
                compare={role:[by_label[f'dense-{role}-{i}'][0]['phases']['dialog_ready_ms'] for i in range(1,6)]
                         for role in ('base','candidate')}
                evidence=dict(open_ms=compare,medians={k:statistics.median(v) for k,v in compare.items()},
                              routes={label:cuts(label) for label in by_label})
                print('QUEUE-PRODUCT-GATE',json.dumps(evidence),flush=True)
                self.assertTrue(any(route['cuts'] for i in range(1,6) for route in cuts(f'dense-base-{i}').values()),
                                'The published 686 did not reproduce the fault in this comparison')
                for i in range(1,6):
                    self.assertFalse(any(any(route.values()) for route in cuts(f'dense-candidate-{i}').values()),i)
                self.assertLessEqual(evidence['medians']['candidate'],evidence['medians']['base'],evidence['medians'])
                subprocess.run([sys.executable,'-m','unittest','native_audio.test_audio_thread_priority',
                                'native_audio.test_remote_pcm_loopback.PcmLoopback.test_server_agc_pcm_is_shared_by_direct_and_tunnel','-v'],
                               cwd=paths['candidate'],env=env,check=True,timeout=90)
            finally:
                for path in paths.values():
                    subprocess.run(['git','worktree','remove','--force',str(path)],cwd=ROOT,check=True)
