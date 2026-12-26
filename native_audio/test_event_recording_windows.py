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
                monitor_build=Path(tmp)/'monitor-build'
                subprocess.run(['cmake','-S',str(ROOT/'packaging/diagnostics/monitor_clock'),
                                '-B',str(monitor_build),'-A','x64'],check=True,timeout=60)
                subprocess.run(['cmake','--build',str(monitor_build),'--config','Release'],check=True,timeout=60)
                lab_dll=monitor_build/'Release'/'srb_lab_monitor.dll'
                self.assertTrue(lab_dll.is_file())
                env['SRB_NATIVE_MONITOR_LAB']=str(lab_dll)
                probe = ROOT / 'packaging/diagnostics/683-window-pcm-audit.py'
                common=['--carga','--mmcss','--native-monitor','--reference-monitor-clock']
                cases=[]
                for i in range(1,3):
                    for role in (('base','candidate') if i%2 else ('candidate','base')):
                        extra=['--observe-product-priority'] if role=='candidate' else []
                        cases.append((f'idle-{role}-{i}',role,'reposo',[*common,*extra]))
                for i in range(1,4):
                    for role in (('base','candidate') if i%2 else ('candidate','base')):
                        extra=['--observe-product-priority'] if role=='candidate' else []
                        cases.append((f'dense-{role}-{i}',role,'opciones-densas',[*common,*extra]))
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
                def monitor(row):
                    output=row['outputs']['monitor']
                    delta=row['phases']['monitor_output_delta']
                    return dict(cuts=sum(output['phase_discontinuities']),silence=len(output['silence_at_ms']),
                                stalls=output['late_intervals'],delivery_ms=output['max_delivery_ms'],
                                fifo_underflow=delta.get('underflow',0),fifo_overflow=delta.get('overflow',0),
                                native_dispatch_evictions=row['queue_drops'].get('monitor',0))
                values={label:monitor(row) for label,(row,traces) in by_label.items()}
                def clean(v):return not any(v[k] for k in ('cuts','silence','fifo_underflow','fifo_overflow','stalls'))
                idle={k:clean(v) for k,v in values.items() if k.startswith('idle-')}
                print('MONITOR-PRODUCT-GATE',json.dumps(dict(rows=values,idle=idle)),flush=True)
                self.assertEqual(len(idle),4)
                self.assertTrue(all(idle.values()),'Software monitor clock not calibrated under this load')
                self.assertTrue(all(clean(values[f'dense-candidate-{i}']) for i in range(1,4)),values)
            finally:
                for path in paths.values():
                    subprocess.run(['git','worktree','remove','--force',str(path)],cwd=ROOT,check=True)
