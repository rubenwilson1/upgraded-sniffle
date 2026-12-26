"""Independent Windows PCM measurements. No edits to Dev defaults or settings."""
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

class FiftyMsStudy(unittest.TestCase):
    def test_windows_pcm_pairs(self):
        self.assertEqual(sys.platform,'win32')
        self.assertEqual(os.environ.get('RUNNER_ENVIRONMENT'),'github-hosted')
        root=Path(__file__).resolve().parents[1]
        probe=root/'packaging/diagnostics/latency-playlist-pcm.py'
        cases=[
            ('tonal-ready','tonal',['--ready','--queued']),
            ('music-like-ready','music-like',['--ready','--queued']),
            ('cold-music-80','music-like',['--cold','--queued','--delay','.080']),
            ('cold-music-125','music-like',['--cold','--queued','--delay','.125']),
            ('short-music','music-like',['--ready','--queued','--duration','.75']),
            ('queue-change','tonal',['--change-queue','--change-after-ms','1100','--delay','.060']),
            ('matched','matched',['--ready','--in','auto']),
            ('opposed','opposed',['--ready','--in','auto']),
        ]
        rows=[]; misses=[]
        for index,(case,kind,extra) in enumerate(cases):
            for seconds in (('.10','.05') if index % 2 else ('.05','.10')):
                params=[seconds if x=='auto' else x for x in extra]
                duration=[] if '--duration' in params else ['--duration','2.8']
                result=subprocess.run([sys.executable,'-u',str(probe),'principal',*duration,'--out',seconds,
                    '--overlap',seconds,'--short-fade-study',kind,*params],cwd=root,
                    env=dict(os.environ,PYTHONUTF8='1',QT_QPA_PLATFORM='offscreen'),
                    capture_output=True,text=True,errors='replace',timeout=26)
                witness=[x for x in result.stdout.splitlines() if x.startswith('SHORT-WINDOWS ')]
                if result.returncode or len(witness)!=1:
                    print('STUDY-MISSING',case,seconds,result.stdout[-3500:],result.stderr[-2500:],flush=True)
                    misses.append((case,seconds)); continue
                row=json.loads(witness[0].split(' ',1)[1]); row['case']=case
                rows.append(row);print('STUDY-PAIR',json.dumps(row),flush=True)
        print('STUDY-COUNTS',len(rows),len(misses),flush=True)
        self.assertFalse(misses,misses)
        self.assertTrue(all(not r['queue_drops'] for r in rows), 'Discard delivery-overflow cases')
