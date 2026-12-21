"""Verify independent scheduled recording and inert legacy Planner recording flags."""
import os
from pathlib import Path
import subprocess
import sys
import unittest


@unittest.skipUnless(sys.platform == 'win32' and os.environ.get('GITHUB_ACTIONS') == 'true'
                     and os.environ.get('RUNNER_ENVIRONMENT') == 'github-hosted',
                     'Disposable Windows CI only')
class EventRecording(unittest.TestCase):
    def original_test_recording_window_rules(self):
        root = Path(__file__).resolve().parents[1]
        proof = subprocess.run([sys.executable, '-m', 'unittest', 'discover', '-s', 'tests', '-p', 'test_recording_schedule.py', '-v'],
                               cwd=root, capture_output=True, text=True, timeout=20)
        self.assertEqual(proof.returncode, 0, proof.stdout + '\n' + proof.stderr)
        for required_case in ('test_union_of_weekdays_and_specific_dates_crosses_midnight',
                              'test_continuous_dates_keep_one_session_for_42_hours',
                              'test_manual_stop_of_multi_day_interval_does_not_restart_after_midnight',
                              'test_range_requires_both_dates_and_increasing_datetime'):
            self.assertRegex(proof.stderr, rf'(?m)^{required_case} .* \.\.\. ok$')

    def original_test_automatic_recording_and_legacy_flags(self):
        root = Path(__file__).resolve().parents[1]
        scripts = root / 'packaging' / 'diagnostics'
        cases = [('recording-schedule.py', (), 'WAV real cruza medianoche sin Planificador')]
        cases.extend(('event-recording.py', (scenario,), 'PASS Planificador legado')
                     for scenario in ('normal', 'immediate', 'overlay', 'm3u', 'scheduled', 'during-music', 'relay', 'remote'))
        for script, args, marker in cases:
            with self.subTest(script=script, args=args):
                result = subprocess.run([sys.executable, '-u', '-X', 'faulthandler', str(scripts/script), *args],
                                        cwd=root, env=dict(os.environ, QT_QPA_PLATFORM='offscreen'),
                                        capture_output=True, text=True, timeout=70)
                self.assertEqual(result.returncode, 0, result.stdout + '\n' + result.stderr)
                self.assertIn(marker, result.stdout)
                if script == 'recording-schedule.py':
                    self.assertIn('intervalo continuo de 42 horas de reloj', result.stdout)
                print(result.stdout.strip(), flush=True)

    def test_capture_public_tutorial_demonstration(self):
        import base64, hashlib, io, tempfile, zipfile
        root=Path(__file__).resolve().parents[1]
        scripts=root/'packaging'/'diagnostics'
        with tempfile.TemporaryDirectory() as dirpath:
            out=Path(dirpath)
            statuses={}
            for name,script,opts,budget in (
                ('ui','capturar-videoguia.py',{'QT_QPA_PLATFORM':'windows','QT_SCALE_FACTOR':'1'},55),
                ('installer','capturar-instalador-videoguia.py',{},225),
            ):
                try:
                    proof=subprocess.run([sys.executable,'-u',str(scripts/script),str(out)],cwd=root,
                                         env=dict(os.environ,PYTHONUTF8='1',**opts),capture_output=True,text=True,
                                         encoding='utf8',errors='replace',timeout=budget)
                    print(proof.stdout,flush=True);print(proof.stderr,flush=True)
                    statuses[name]=proof.returncode
                except subprocess.TimeoutExpired:
                    statuses[name]=124
            result=io.BytesIO()
            with zipfile.ZipFile(result,'w',zipfile.ZIP_DEFLATED,compresslevel=6) as zipped:
                for item in sorted(out.iterdir()):
                    if item.suffix.lower() in ('.png','.mp3','.json'):zipped.write(item,item.name)
            raw=result.getvalue();b64=base64.b64encode(raw).decode()
            print('TUTORIAL-ZIP-SHA256 '+hashlib.sha256(raw).hexdigest(),flush=True)
            for offset in range(0,len(b64),640):print(f'TUTORIAL-ZIP {offset//640:05d} {b64[offset:offset+640]}')
            print('TUTORIAL-RESULT',statuses,flush=True)
            self.assertEqual(statuses['ui'],0,statuses)
