"""Off-air, alternating paired Windows test for the exact unmarked handoff gate."""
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
             '685':'4027a0a66cafa810e14d47d985ff806b1ec2a04a'}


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
                for cycle in range(1,7):
                    for version in (REVISIONS if cycle%2 else reversed(REVISIONS)):
                        path=worktrees[version]
                        env=dict(os.environ,QT_QPA_PLATFORM='offscreen',PYTHONUTF8='1',SRB_TRIAL_ROOT=str(path))
                        mode='early-control' if cycle==6 else 'wait' if cycle%2==0 or cycle==5 else 'none'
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
                self.assertEqual(len(results),12)
                for row in results:
                    if row['mode']=='early-control':
                        measure=row['metrics']
                        self.assertTrue(row['code'] and measure and measure['delay_ms']<-1 and measure['wait'][0]['returned_ms']<0,row)
            finally:
                for path in worktrees.values():
                    subprocess.run(['git','worktree','remove','--force',str(path)],cwd=ROOT,check=True)
