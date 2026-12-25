"""Windows Qt/PCM regression along the actual playlist and Planner routes."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(sys.platform == 'win32', 'Requires the Windows audio build')
class IntegratedLatencyWindows(unittest.TestCase):
    def run_pcm(self, filename, arguments=(), extra=None, line_prefix='{'):
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', OMP_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1')
        env.update(extra or {})
        for key in ('SRB_TRIAL_ROOT', 'SRB_FIXTURE_OPEN_DELAY'):
            env.pop(key, None)
        result = subprocess.run([sys.executable,'-u',str(ROOT/'packaging'/'diagnostics'/filename),*arguments],
                                cwd=ROOT,env=env,capture_output=True,text=True,errors='replace',timeout=70)
        output = result.stdout + '\n' + result.stderr
        self.assertEqual(result.returncode,0,output)
        line = next((line for line in result.stdout.splitlines() if line.startswith(line_prefix)),None)
        self.assertIsNotNone(line,output)
        print(line,flush=True)
        return json.loads(line) if line_prefix == '{' else line

    def test_prepared_short_immediate_has_no_long_hole(self):
        sample = self.run_pcm('latency-scheduler-pcm.py',('--interval','50','--handoff','.05','--slow-open','150'))
        marks = sample['marks_after_due_ms']
        self.assertEqual(sample['handoff_s'], .05)
        self.assertIn('inicio_apertura', marks, sample)
        self.assertIn('usa_audio_preparado', marks, sample)
        self.assertLess(marks['inicio_apertura'], 0)
        self.assertGreaterEqual(marks['primer_pcm'], 0)
        self.assertLessEqual(marks['llamada_reproducir_evento'] - marks['inicio_fundido_independiente'], 130)
        self.assertLessEqual(sample['pcm_gap_ms'], 125)

    def test_half_second_queue_uses_configured_window(self):
        sample = self.run_pcm('latency-playlist-pcm.py',('principal','--queued','--out','.5','--overlap','.5',
                              '--curve','fast','--silence-db','-35','--duration','6','--delay','.15'),line_prefix='PROBE ')
        nominal = re.search(r'start_vs_nominal_end_overlap_ms (-?\d+)', sample)
        self.assertIsNotNone(nominal,sample)
        self.assertLessEqual(abs(int(nominal[1])-500),120,sample)
        self.assertIsNotNone(re.search(r'threshold_overlap_ms [1-9]\d*',sample),sample)

    def test_protected_hour_then_first_long_mp3_of_m3u(self):
        sample = self.run_pcm('latency-event-bridges.py',('hora','150'),{
            'SRB_FIXTURE_EVENT_M3U':'1','SRB_FIXTURE_M3U_30MIN':'1','SRB_FIXTURE_M3U_PRINCIPAL':'1',
            'SRB_FIXTURE_NEXT_MP3':'1'})
        self.assertEqual(sample['list_music_seconds'],1800)
        self.assertGreater(sample['voice_tail_rms_ratio'],.9)
        self.assertGreaterEqual(sample['nominal_gaps_ms'][0],-40)
        self.assertLessEqual(sample['nominal_gaps_ms'][0],125)
        self.assertTrue(sample['list_reads'])
        self.assertEqual(sample['plays'][1][0],'event.mp3')

    def test_preparation_and_delayed_handoff_helpers(self):
        for pattern in ('test_scheduled_audio_prep.py','test_cart_audio_prep.py','test_delayed_music_handoff.py'):
            with self.subTest(pattern=pattern):
                result = subprocess.run([sys.executable,'-m','unittest','discover','-s','tests','-p',pattern,'-v'],
                                        cwd=ROOT,capture_output=True,text=True,errors='replace',timeout=45)
                self.assertEqual(result.returncode,0,result.stdout+'\n'+result.stderr)
                self.assertIn('OK',result.stderr)
