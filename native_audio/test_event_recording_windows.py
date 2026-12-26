"""Off-air PCM timing patch: original, early-return, and cancellation controls."""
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
                plan=[('patch','none'),('685','none'),('patch','wait'),('patch','early-control'),
                      ('685','early-control'),('patch','cancel-control'),('685','cancel-control'),
                      ('patch','early-control'),('patch','cancel-control'),('patch','none')]
                for cycle,(version,mode) in enumerate(plan,1):
                    path=worktrees[version]
                    env=dict(os.environ,QT_QPA_PLATFORM='offscreen',PYTHONUTF8='1',SRB_TRIAL_ROOT=str(path))
                    # Include unmodified fixture calls and different-order traced calls under the same conditions.
                    track=('latency-playlist-pcm-unmarked-audit.py' if mode!='none' else 'latency-playlist-pcm.py')
                    script=((ROOT if mode!='none' else path)/'packaging'/'diagnostics'/track)
                    extra=['--watch-unmarked',mode] if mode!='none' else []
                    run=subprocess.run([sys.executable,'-u',str(script),*args,*extra],cwd=path,env=env,
                                       capture_output=True,encoding='utf8',errors='replace',timeout=24)
                    print('UNMARKED-RAW',version,cycle,mode,run.returncode,run.stdout,run.stderr,flush=True)
                    logs=[json.loads(l.split(' ',1)[1]) for l in run.stdout.splitlines() if l.startswith('UNMARKED-METRICS ')]
                    row=dict(version=version,cycle=cycle,mode=mode,code=run.returncode,
                             metrics=logs[0] if logs else None)
                    results.append(row)
                    print('UNMARKED-ROW',json.dumps(row),flush=True)
                print('UNMARKED-RESULT',json.dumps(results),flush=True)
                self.assertEqual(len(results),len(plan))
                for row in results:
                    measure=row['metrics']
                    mode=row['mode']; version=row['version']
                    if mode=='early-control':
                        self.assertTrue(measure and measure['wait'][0]['returned_ms']<0,row)
                        if version=='patch':
                            self.assertTrue(row['code']==0 and measure['delay_ms']>=0 and
                                            measure['nominal_overlap_ms']>0 and len(measure['wait'])>=2,row)
                        else:
                            self.assertTrue(row['code'] and measure['delay_ms']<-1,row)
                    elif mode=='cancel-control':
                        self.assertTrue(row['code']==0 and measure['cancelled'] and not measure['first_pcm'],row)
                    elif version=='patch':
                        self.assertEqual(row['code'],0,row)
                path=worktrees['patch']
                for test in ('native_audio.test_player_pcm_deadline',
                             'native_audio.test_live_transition_pcm'):
                    run=subprocess.run([sys.executable,'-m','unittest',test,'-v'],cwd=path,
                           env=dict(os.environ,QT_QPA_PLATFORM='offscreen',PYTHONUTF8='1'),timeout=120)
                    self.assertEqual(run.returncode,0,test)
            finally:
                for path in worktrees.values():
                    subprocess.run(['git','worktree','remove','--force',str(path)],cwd=ROOT,check=True)
