"""Verify independent scheduled recording and inert legacy Planner recording flags."""
import os
import re
from pathlib import Path
import subprocess
import sys
import unittest


@unittest.skipUnless(sys.platform == 'win32' and os.environ.get('GITHUB_ACTIONS') == 'true'
                     and os.environ.get('RUNNER_ENVIRONMENT') == 'github-hosted',
                     'Disposable Windows CI only')
class EventRecording(unittest.TestCase):
    def test_delayed_and_invalid_mp3_timing_audit(self):
        root=Path(__file__).resolve().parents[1]
        path=root/'packaging'/'diagnostics'
        tests=(
            ('delayed-original', 'informativo-hourly-pcm.py', ('--retardado','--hour-format','12'), 5),
            ('delayed-reference', 'informativo-hourly-pcm.py', ('--retardado','--hour-format','12','--reference-marker'), 5),
            ('invalid-original', 'locucion-mp3-frontera.py', ('--hour-format','12','--directo','--bad-mp3'), 6),
            ('invalid-calibrate', 'locucion-mp3-frontera.py', ('--hour-format','12','--directo','--bad-mp3','--calibrate-preroll'), 2),
        )
        failures=[]
        for label,script,args,count in tests:
            for index in range(1,count+1):
                print('ANALYSIS-CASE',label,index,flush=True)
                proc=subprocess.run([sys.executable,'-u',str(path/script),*args],cwd=root,
                    env=dict(os.environ,QT_QPA_PLATFORM='offscreen'),capture_output=True,text=True,errors='replace',timeout=45)
                print(proc.stdout,proc.stderr,flush=True)
                print('ANALYSIS-EXIT',label,index,proc.returncode,flush=True)
                if proc.returncode and label!='invalid-calibrate':
                    failures.append((label,index))
        print('ANALYSIS-FAILURES',failures,flush=True)
        self.assertEqual(failures,[],'Unmodified checks and exact reference diagnostics')

    def test_recording_window_rules(self):
        root = Path(__file__).resolve().parents[1]
        proof = subprocess.run([sys.executable, '-m', 'unittest', 'discover', '-s', 'tests', '-p', 'test_recording_schedule.py', '-v'],
                               cwd=root, capture_output=True, text=True, timeout=20)
        self.assertEqual(proof.returncode, 0, proof.stdout + '\n' + proof.stderr)
        for required_case in ('test_union_of_weekdays_and_specific_dates_crosses_midnight',
                              'test_continuous_dates_keep_one_session_for_42_hours',
                              'test_manual_stop_of_multi_day_interval_does_not_restart_after_midnight',
                              'test_range_requires_both_dates_and_increasing_datetime'):
            self.assertRegex(proof.stderr, rf'(?m)^{required_case} .* \.\.\. ok$')

    def test_automatic_recording_and_legacy_flags(self):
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

    def test_hourly_real_audio_adheres_to_next_track_lead(self):
        root=Path(__file__).resolve().parents[1]
        script=root/'packaging'/'diagnostics'/'latency-event-bridges.py'
        for case,mode,value,options in (
                ('informativo', 'hora', '.35', {'SRB_FIXTURE_BULLETIN':'1'}),
                ('informativo-cero', 'hora', '0', {'SRB_FIXTURE_BULLETIN':'1'}),
                ('informativo-largo', 'hora', '2', {'SRB_FIXTURE_BULLETIN':'1','SRB_HOUR_BULLETIN_SAME':'1'}),
                ('planificador-archivo', 'hora', '.35', {}),
                ('ogg', 'hora-sola', '.35', {'SRB_HOUR_NEXT_EXT':'.ogg'}),
                ('carpeta', 'hora-sola', '.35', {'SRB_HOUR_NEXT_RANDOM':'1'}),
                ('rotacion', 'hora-sola', '.35', {'SRB_HOUR_NEXT_ROT':'1'})):
            with self.subTest(case=case):
                env=dict(os.environ, QT_QPA_PLATFORM='offscreen', SRB_FIXTURE_LONG_RETURN='1',
                         SRB_FIXTURE_HOUR_BLEND=value, SRB_HOUR_EXPECT_LEAD=value, **options)
                proc=subprocess.run([sys.executable,'-u',str(script),mode,'0'],cwd=root,env=env,
                    capture_output=True,text=True,errors='replace',timeout=30)
                self.assertEqual(proc.returncode,0,proc.stdout+'\n'+proc.stderr)
                print('HOURLY-NEXT',case,proc.stdout.splitlines()[-1],flush=True)
    def test_manual_enlatado_alt_p_foreground_and_playback(self):
        root=Path(__file__).resolve().parents[1]
        script=root/'packaging'/'diagnostics'/'enlatado-alt-p.py'
        proc=subprocess.run([sys.executable,'-u',str(script)],cwd=root,
            env=dict(os.environ,QT_QPA_PLATFORM='offscreen'),capture_output=True,text=True,errors='replace',timeout=30)
        self.assertEqual(proc.returncode,0,proc.stdout+'\n'+proc.stderr)
        self.assertIn('ALT-P-PASS',proc.stdout)
        self.assertIn('ALT-P-PCM',proc.stdout)
        print(proc.stdout.strip(),flush=True)

    def test_preview_eq_agc_ok_persists_and_receiver_has_two_combos(self):
        root=Path(__file__).resolve().parents[1]
        script=root/'packaging'/'diagnostics'/'preescucha-guardar-ok.py'
        for command,marker in (([str(script)],'PREVIEW-OK-PASS'),
                               (['-m','unittest','-v','tests.test_remote_pcm_format_picker'],'Ran 2 tests')):
            with self.subTest(case=marker):
                proc=subprocess.run([sys.executable,'-u',*command],cwd=root,
                    env=dict(os.environ,QT_QPA_PLATFORM='offscreen'),capture_output=True,
                    text=True,errors='replace',timeout=35)
                self.assertEqual(proc.returncode,0,proc.stdout+'\n'+proc.stderr)
                output=proc.stdout+'\n'+proc.stderr
                self.assertIn(marker,output)
                print(output.strip(),flush=True)

    def test_informativo_folder_advances_previous_hourly_voice(self):
        root=Path(__file__).resolve().parents[1]
        script=root/'packaging'/'diagnostics'/'informativo-carpeta-adelanto.py'
        for case, marker in (('carpeta','FOLDER-LEAD-PASS carpeta'),('renovado','FOLDER-LEAD-PASS renovado'),
                             ('caducado','FOLDER-LEAD-EXPIRED')):
            with self.subTest(case=case):
                proc=subprocess.run([sys.executable,'-u',str(script),case],cwd=root,
                                     env=dict(os.environ,QT_QPA_PLATFORM='offscreen'),capture_output=True,
                                     text=True,errors='replace',timeout=28)
                self.assertEqual(proc.returncode,0,proc.stdout+'\n'+proc.stderr)
                self.assertIn(marker,proc.stdout)
                print(proc.stdout.strip(),flush=True)


    def test_cold_bulletin_gate_exact_windows_repeated(self):
        root=Path(__file__).resolve().parents[1]
        script=root/'packaging'/'diagnostics'/'informativo-hourly-pcm.py'
        failures=[]
        for attempt in range(1,9):
            print(f'COLD-TRIAL {attempt}',flush=True)
            proc=subprocess.run([sys.executable,'-u',str(script),'--hour-format','12','--directo',
                     '--retardado','--boletin-frio','--tocks'],cwd=root,
                     env=dict(os.environ,QT_QPA_PLATFORM='offscreen',SRB_TRACE_COLD_GATE='1'),
                     capture_output=True,text=True,errors='replace',timeout=25)
            print(proc.stdout+proc.stderr,flush=True)
            if proc.returncode or re.search(r'(?m)^COLD-RELEASE-RETURN [0-9.]+ [0-9.]+ 0\.0$', proc.stdout) is None:
                failures.append(attempt)
        print(f'COLD-TRIALS failures={failures} total=8',flush=True)
        self.assertEqual(failures, [], 'A cold bulletin lost the exact PCM boundary')
