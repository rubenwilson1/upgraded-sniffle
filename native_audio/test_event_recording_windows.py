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
SOURCE = '0b8949fb0167992bb5b821650fa8d9c30930d2f2'


class UIWindowsQueueTrace(unittest.TestCase):
    def test_exact_686(self):
        self.assertEqual(sys.platform, 'win32')
        self.assertEqual(os.environ.get('RUNNER_ENVIRONMENT'), 'github-hosted')
        modified_native = subprocess.check_output(
            ['git', 'diff', '--name-only', SOURCE, 'HEAD', '--', 'native_audio',
             ':!native_audio/test_event_recording_windows.py'], cwd=ROOT, text=True).splitlines()
        self.assertEqual(modified_native, ['native_audio/mixer.cpp'])
        with tempfile.TemporaryDirectory(prefix='srb-686-queue-ab-') as tmp:
            path = Path(tmp) / '686'
            subprocess.run(['git', 'worktree', 'add', '--detach', str(path), SOURCE], cwd=ROOT, check=True)
            try:
                self.assertEqual(subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=path, text=True).strip(), SOURCE)
                for asset in ('srb_audio.dll', 'libssl-3-x64.dll', 'libcrypto-3-x64.dll', 'ffmpeg.exe'):
                    shutil.copy2(ROOT / asset, path / asset)
                env = dict(os.environ, PYTHONUTF8='1', QT_QPA_PLATFORM='windows')
                probe = ROOT / 'packaging/diagnostics/683-window-pcm-audit.py'
                pressure = ['--carga']
                cases = [('idle-loaded-base','reposo',pressure),
                         ('idle-loaded-prioridad','reposo',[*pressure,'--consumer-mmcss'])]
                modes = {'base':[], 'filtro':['--filter-early-types'], 'prioridad':['--consumer-mmcss'],
                         'ambos':['--filter-early-types','--consumer-mmcss']}
                for i, order in enumerate((('base','filtro','prioridad','ambos'),
                                           ('ambos','prioridad','filtro','base'),
                                           ('prioridad','base','ambos','filtro')),1):
                    for mode in order:
                        opts=[*pressure,'--trace-options',*modes[mode]]
                        if i==1 and mode in ('base','ambos'):opts.append('--verify-access')
                        cases.append((f'dense-{mode}-{i}','opciones-densas',opts))
                rows = []
                access = {}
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
                            if line.startswith('SRB-OPTIONS-ACCESS '):
                                access[label] = json.loads(line.split(' ', 1)[1])
                                print('QUEUE-ACCESS', label, json.dumps(access[label]), flush=True)
                            if line.startswith('SRB-UI-PCM '):
                                row = json.loads(line.split(' ', 2)[2])
                        self.assertEqual(set(traces), {'encoder', 'grabador', 'server'})
                        self.assertIsNotNone(row)
                        print('QUEUE-UI', label, json.dumps(row), flush=True)
                        rows.append(row)
                self.assertEqual(len(rows), len(cases))
                options = [row['phases']['widget_signature'] for row in rows if 'widget_signature' in row['phases']]
                self.assertEqual(len(options), 12)
                self.assertEqual(access['dense-base-1'],access['dense-ambos-1'])
                self.assertTrue(all(v == options[0] for v in options))
            finally:
                subprocess.run(['git', 'worktree', 'remove', '--force', str(path)], cwd=ROOT, check=True)
