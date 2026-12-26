"""Instrumented destination queues against otherwise exact 683, GitHub Windows only."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SOURCE = 'bc60e0f58fe59de3349e273c5ae5ca2080a9f172'


class UIWindowsQueueTrace(unittest.TestCase):
    def test_exact_683(self):
        self.assertEqual(sys.platform, 'win32')
        self.assertEqual(os.environ.get('RUNNER_ENVIRONMENT'), 'github-hosted')
        modified_native = subprocess.check_output(
            ['git', 'diff', '--name-only', SOURCE, 'HEAD', '--', 'native_audio',
             ':!native_audio/test_event_recording_windows.py'], cwd=ROOT, text=True).splitlines()
        self.assertEqual(modified_native, ['native_audio/mixer.cpp'])
        with tempfile.TemporaryDirectory(prefix='srb-683-queues-') as tmp:
            path = Path(tmp) / '683'
            subprocess.run(['git', 'worktree', 'add', '--detach', str(path), SOURCE], cwd=ROOT, check=True)
            try:
                self.assertEqual(subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=path, text=True).strip(), SOURCE)
                for asset in ('srb_audio.dll', 'libssl-3-x64.dll', 'libcrypto-3-x64.dll', 'ffmpeg.exe'):
                    shutil.copy2(ROOT / asset, path / asset)
                env = dict(os.environ, PYTHONUTF8='1', QT_QPA_PLATFORM='windows')
                probe = ROOT / 'packaging/diagnostics/683-window-pcm-audit.py'
                pressure = ['--carga']
                cases = [('idle-a', 'reposo', pressure), ('idle-b', 'reposo', pressure),
                         ('python-control', 'control-python', []),
                         ('dense-unloaded', 'opciones-densas', ['--trace-options']),
                         ('dense-loaded-original', 'opciones-densas', [*pressure, '--trace-options'])]
                for i in range(1, 4):
                    modes = ('observe', 'yield') if i % 2 else ('yield', 'observe')
                    for mode in modes:
                        cases.append((f'dense-{mode}-{i}', 'opciones-densas',
                                      [*pressure, '--trace-options', '--options-checkpoint', mode]))
                rows = []
                for label, case, opts in cases:
                    with self.subTest(label=label):
                        cmd = [sys.executable, '-u', str(probe), case, '--product-root', str(path),
                               '--procesor', '--mmcss', '--dense-list', '--queue-trace', *opts]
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
                            if line.startswith('SRB-UI-PCM '):
                                row = json.loads(line.split(' ', 2)[2])
                        self.assertEqual(set(traces), {'encoder', 'grabador', 'server'})
                        self.assertIsNotNone(row)
                        print('QUEUE-UI', label, json.dumps(row), flush=True)
                        rows.append(row)
                        if label == 'python-control':
                            evictions = {k:sum(bool(e[3]) for e in v['events'] if 0 <= e[0] <= 320) for k,v in traces.items()}
                            burst = {k:sum(e[1] == 1 for e in v['events'] if 0 <= e[0] <= 285) for k,v in traces.items()}
                            print('QUEUE-CONTROL', json.dumps(dict(pushes=burst, evictions=evictions)), flush=True)
                self.assertEqual(len(rows), len(cases))
                options = [row['phases']['widget_signature'] for row in rows if 'widget_signature' in row['phases']]
                self.assertEqual(len(options), 8)
                self.assertTrue(all(v == options[0] for v in options))
            finally:
                subprocess.run(['git', 'worktree', 'remove', '--force', str(path)], cwd=ROOT, check=True)
