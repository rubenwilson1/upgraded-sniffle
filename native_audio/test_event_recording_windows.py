"""Diagnostic branch only: compare cold programme transitions on both revisions."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
BASE='69a275dd935495e59b63b6245a301d8c21661510'


class ColdTransitionComparison(unittest.TestCase):
    def test_repeated_measurement_same_host(self):
        with tempfile.TemporaryDirectory(prefix='srb-cold-comparison-') as tmp:
            base=Path(tmp)/'baseline'
            prepare=subprocess.run(['git','worktree','add','--detach',str(base),BASE],cwd=ROOT,
                                   capture_output=True,text=True,timeout=60)
            self.assertEqual(prepare.returncode,0,prepare.stderr)
            try:
                for name in ('srb_audio.dll','libssl-3-x64.dll','libcrypto-3-x64.dll','ffmpeg.exe'):
                    shutil.copy2(ROOT/name,base/name)
                env=dict(os.environ,SRB_FIXTURE_EVENT_IMMEDIATE='1',SRB_FIXTURE_EVENT_M3U='1',
                         SRB_FIXTURE_M3U_PRINCIPAL='1',SRB_FIXTURE_EVENT_COLD='1',
                         SRB_FIXTURE_FINE_OVERLAP='1',PYTHONIOENCODING='utf-8')
                failures=[]
                for sample in range(3):
                    for label, work in (('585',base),('588',ROOT)):
                        result=subprocess.run([sys.executable,'-u','packaging/diagnostics/latency-event-bridges.py',
                                               'folder','150'],cwd=work,env=env,capture_output=True,
                                              text=True,encoding='utf-8',errors='replace',timeout=45)
                        self.assertEqual(result.returncode,0,result.stdout+'\n'+result.stderr)
                        rows=[line for line in result.stdout.splitlines() if line.startswith('{')]
                        self.assertTrue(rows,result.stdout)
                        data=json.loads(rows[-1]); overlap=data['fine_overlap_ms']['0.003']
                        print('COLD A/B',label,sample+1,'ms',overlap,'limit',215,260,'gaps',data['audible_gaps_ms'],
                              'opens',data['opens'],'plays',data['plays'],'prepped',data['prepared_pcm_used'],flush=True)
                        if not 215<=overlap<=260 or 'event.wav' not in data['prepared_pcm_used']:
                            failures.append((label,sample+1,overlap))
                self.assertFalse(failures,failures)
            finally:
                remove=subprocess.run(['git','worktree','remove','--force',str(base)],cwd=ROOT,
                                      capture_output=True,text=True,timeout=30)
                self.assertEqual(remove.returncode,0,remove.stderr)
