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
REVISIONS = {'deadline':'fd3d5bcba99ffee8fe194207f2b4c6a64298cd1d',
             'candidate':'0b8949fb0167992bb5b821650fa8d9c30930d2f2'}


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
                path=worktrees['candidate']
                for test in ('native_audio.test_player_pcm_deadline', 'native_audio.test_live_transition_pcm'):
                    cmd=[sys.executable,'-m','unittest',test,'-v']
                    result=subprocess.run(cmd,cwd=path,env=dict(os.environ,QT_QPA_PLATFORM='offscreen',PYTHONUTF8='1'),timeout=120)
                    print('DEADLINE-SUITE',test,result.returncode,flush=True)
                    self.assertEqual(result.returncode,0,test)
                plan=[]
                for repeat in range(3):
                    order=('deadline','candidate') if repeat%2==0 else ('candidate','deadline')
                    plan.extend((version,'late-old-ingress') for version in order)
                plan.extend(('candidate','observer') for _ in range(4))
                plan.extend(('candidate','cancel') for _ in range(2))
                for cycle,(version,mode) in enumerate(plan,1):
                    path=worktrees[version]
                    env=dict(os.environ,QT_QPA_PLATFORM='offscreen',PYTHONUTF8='1',SRB_TRIAL_ROOT=str(path))
                    script=ROOT/'packaging'/'diagnostics'/'latency-playlist-pcm-unmarked-audit.py'
                    extra=['--watch-unmarked','wait','--dual-capture','--deck-inputs']
                    if mode=='cancel': extra[1]='cancel-control'
                    if mode=='late-old-ingress': extra.extend(('--hold-old-ingress-blocks','2'))
                    run=subprocess.run([sys.executable,'-u',str(script),*args,*extra],cwd=path,env=env,
                                       capture_output=True,encoding='utf8',errors='replace',timeout=24)
                    print('UNMARKED-RAW',version,cycle,mode,run.returncode,run.stdout,run.stderr,flush=True)
                    logs=[json.loads(l.split(' ',1)[1]) for l in run.stdout.splitlines() if l.startswith('UNMARKED-METRICS ')]
                    row=dict(version=version,cycle=cycle,mode=mode,code=run.returncode,metrics=logs[0] if logs else None)
                    results.append(row)
                    print('UNMARKED-ROW',json.dumps(row),flush=True)
                print('UNMARKED-RESULT',json.dumps(results),flush=True)
                self.assertEqual(len(results),len(plan))
                forced=[]
                for row in results:
                    m=row['metrics']
                    self.assertTrue(m,row)
                    if row['mode']=='cancel':
                        self.assertEqual(row['code'],0,row)
                        self.assertTrue(m['cancelled'] and not m['first_pcm'],row)
                        continue
                    d=m['dual']; q=m['ingress']
                    self.assertFalse(d['pcm_mismatch_ids'],row)
                    self.assertFalse(d['missing_before_drain'] or d['missing_after_drain'],row)
                    self.assertEqual(q['input_overlap_ms'],d['pre_marker_overlap_ms'],row)
                    self.assertTrue(all(q['same_marker_frames']),row)
                    if row['mode']=='late-old-ingress':
                        self.assertGreaterEqual(q['old']['push_block']-q['old']['submit_block'],2,row)
                        self.assertGreaterEqual(q['old']['controlled_hold_ms'],59,row)
                    if row['version']=='deadline':
                        forced.append(row)
                    else:
                        self.assertEqual(row['code'],0,row)
                        self.assertEqual(len(q['gates']),1,row)
                        self.assertTrue(q['gates'][0][3],row)
                        # In a deliberately late outgoing start the exact cursor
                        # must correct acoustic overlap, not only pass a wall deadline.
                        if row['mode']=='late-old-ingress':
                            self.assertLessEqual(abs(m['marker_overlap_ms']-100),1,row)
                self.assertTrue(any(m['code'] and m['metrics']['marker_overlap_ms']>=140 and
                                    m['metrics']['delay_ms']>=0 for m in forced),forced)
            finally:
                for path in worktrees.values():
                    subprocess.run(['git','worktree','remove','--force',str(path)],cwd=ROOT,check=True)
