"""Measure two different 150 ms controls without changing defaults or any live profile."""
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

class EntradaOSolape(unittest.TestCase):
    def test_windows(self):
        self.assertEqual(sys.platform,'win32')
        self.assertEqual(os.environ.get('RUNNER_ENVIRONMENT'),'github-hosted')
        root=Path(__file__).resolve().parents[1]
        probe=root/'packaging/diagnostics/latency-playlist-pcm.py'
        rows=[]; misses=[]
        alternatives=[('reference','0','.10'),('overlap-150','0','.15'),('entrance-150','.15','.10')]
        for repetition in (1,2):
            for i,delay in enumerate((0,75,125,150)):
                for case,fade,window in (alternatives if (repetition+i)%2 else alternatives[::-1]):
                    result=subprocess.run([sys.executable,'-u',str(probe),'principal','--duration','2.20',
                        '--in',fade,'--out',window,'--overlap',window,'--short-fade-study','music-like','--queued','--ready',
                        '--first-ingress-hold-ms',str(delay)],cwd=root,
                        env=dict(os.environ,PYTHONUTF8='1',QT_QPA_PLATFORM='offscreen'),
                        capture_output=True,text=True,errors='replace',timeout=26)
                    witness=[x for x in result.stdout.splitlines() if x.startswith('SHORT-WINDOWS ')]
                    if result.returncode or len(witness)!=1:
                        print('SCOPE-MISSING',repetition,delay,case,result.stdout[-3000:],result.stderr[-2200:],flush=True)
                        misses.append((repetition,delay,case));continue
                    row=json.loads(witness[0].split(' ',1)[1]);row.update(repetition=repetition,case=case)
                    rows.append(row);print('SCOPE-ROW',json.dumps(row),flush=True)
        print('SCOPE-COUNTS',len(rows),len(misses),flush=True)
        self.assertFalse(misses,misses)
        self.assertTrue(all(not r['queue_drops'] for r in rows),'Discard delivery-overflow cases')
        self.assertTrue(all(abs(r['marker_overlap_ms']-r['requested_ms'])<=2 and r['flat_frames']<=1
                            for r in rows if not r['first_ingress'][0]['requested_ms']),'Failed no-delay calibration')
        self.assertTrue(all(r['incoming_gains']['10']<.2 and r['incoming_gains']['155']>.95
                            for r in rows if r['case']=='entrance-150'),'Failed positive gain-envelope control')
