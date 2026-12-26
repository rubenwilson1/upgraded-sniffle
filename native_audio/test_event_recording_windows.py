"""Off-air native PCM comparison at the queue input, drain and fixture capture."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
REVISIONS = {'683':'bc60e0f58fe59de3349e273c5ae5ca2080a9f172',
             '685':'4027a0a66cafa810e14d47d985ff806b1ec2a04a',
             'patch':'fd3d5bcba99ffee8fe194207f2b4c6a64298cd1d'}


class WindowsUnmarkedHandoff(unittest.TestCase):
    def test_exact_versions(self):
        self.assertEqual(sys.platform, 'win32')
        self.assertEqual(os.environ.get('RUNNER_ENVIRONMENT'), 'github-hosted')
        with tempfile.TemporaryDirectory(prefix='srb-unmarked-paired-') as tmp:
            worktrees = {}
            try:
                for version, sha in REVISIONS.items():
                    path = Path(tmp)/version
                    subprocess.run(['git','worktree','add','--detach',str(path),sha],cwd=ROOT,check=True)
                    worktrees[version] = path
                    self.assertEqual(subprocess.check_output(['git','rev-parse','HEAD'],cwd=path,text=True).strip(),sha)
                    for asset in ('srb_audio.dll','libssl-3-x64.dll','libcrypto-3-x64.dll','ffmpeg.exe'):
                        shutil.copy2(ROOT/asset,path/asset)
                args=['principal','--out','.10','--duration','5','--overlap','.10','--expect-unmarked-lead','.10']
                results=[]
                path=worktrees['patch']
                for test in ('native_audio.test_player_pcm_deadline', 'native_audio.test_live_transition_pcm'):
                    cmd=[sys.executable,'-m','unittest',test,'-v']
                    result=subprocess.run(cmd,cwd=path,env=dict(os.environ,QT_QPA_PLATFORM='offscreen',PYTHONUTF8='1'),timeout=120)
                    print('DEADLINE-SUITE',test,result.returncode,flush=True)
                plan=[]
                for repetition in range(4):
                    order=('683','685','patch') if repetition%2==0 else ('patch','685','683')
                    plan.extend((version,'observer') for version in order)
                plan.extend((version,'observer') for version in ('683','patch','patch','685','patch','patch'))
                plan.extend(('patch',mode) for mode in ('drop-control','queue-control'))
                for cycle,(version,mode) in enumerate(plan,1):
                    path=worktrees[version]
                    env=dict(os.environ,QT_QPA_PLATFORM='offscreen',PYTHONUTF8='1',SRB_TRIAL_ROOT=str(path))
                    script=ROOT/'packaging'/'diagnostics'/'latency-playlist-pcm-unmarked-audit.py'
                    extra=['--watch-unmarked','wait','--dual-capture']
                    if mode=='drop-control': extra.append('--omit-capture-blocks')
                    if mode=='queue-control': extra.append('--stall-queue-reader')
                    run=subprocess.run([sys.executable,'-u',str(script),*args,*extra],cwd=path,env=env,
                                       capture_output=True,encoding='utf8',errors='replace',timeout=24)
                    print('UNMARKED-RAW',version,cycle,mode,run.returncode,run.stdout,run.stderr,flush=True)
                    logs=[json.loads(l.split(' ',1)[1]) for l in run.stdout.splitlines() if l.startswith('UNMARKED-METRICS ')]
                    row=dict(version=version,cycle=cycle,mode=mode,code=run.returncode,metrics=logs[0] if logs else None)
                    results.append(row)
                    print('UNMARKED-ROW',json.dumps(row),flush=True)
                print('UNMARKED-RESULT',json.dumps(results),flush=True)
                self.assertEqual(len(results),len(plan))
                for row in results:
                    measure=row['metrics']
                    self.assertTrue(measure,row)
                    dual=measure['dual']
                    self.assertFalse(dual['pcm_mismatch_ids'],row)
                    if row['mode']=='drop-control':
                        self.assertEqual(len(dual['missing_after_drain']),2,row)
                        self.assertFalse(dual['missing_before_drain'],row)
                        self.assertEqual(dual['native_evictions'],0,row)
                    if row['mode']=='queue-control':
                        self.assertFalse(dual['missing_after_drain'],row)
                        self.assertGreaterEqual(len(dual['missing_before_drain']),2,row)
                        self.assertEqual(len(dual['missing_before_drain']),dual['native_evictions'],row)
                    missing=len(dual['missing_after_drain'])+len(dual['missing_before_drain'])
                    expected=round(missing*measure['block_size']*1000/measure['sample_rate'])
                    self.assertLessEqual(abs(measure['tail_deficit_ms']-dual['pre_tail_deficit_ms']-expected),1,row)
                    self.assertLessEqual(abs(measure['marker_overlap_ms']-dual['pre_marker_overlap_ms']),1,row)
            finally:
                for path in worktrees.values():
                    subprocess.run(['git','worktree','remove','--force',str(path)],cwd=ROOT,check=True)
