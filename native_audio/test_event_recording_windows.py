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
    def test_bulletin_strict_measuring_controls(self):
        path=Path(__file__).resolve().parents[1]/'packaging'/'diagnostics'
        cases=(
            ('pcm_cold_spectral_witness.py', (),0,'PASS EARLY-NEWS-RESIDUE retained window'),
            ('informativo-hourly-pcm.py', ('--retardado','--hour-format','12','--sample-exact-delayed'),0,
             'PASS signed boundary controls -956,-1,0,+1,+956 samples'),
            ('locucion-mp3-frontera.py', ('--directo','--hour-format','12','--bad-mp3','--calibrate-preroll'),0,
             'PASS reject and scheduled first-audio timing stays within 300 ms'),
            ('locucion-mp3-frontera.py', ('--directo','--hour-format','12','--bad-mp3','--calibrate-preroll','--calibrate-real-delay'),1,
             'real rejection-to-bulletin latency outside 300 ms'),
        )
        for script,args,status,witness in cases:
            with self.subTest(case=args):
                r=subprocess.run([sys.executable,'-u',str(path/script),*args],cwd=path.parents[1],
                    env=dict(os.environ,QT_QPA_PLATFORM='offscreen'),capture_output=True,text=True,errors='replace',timeout=30)
                log=r.stdout+'\n'+r.stderr
                print('STRICT-CASE',args,r.returncode,flush=True)
                print(log,flush=True)
                self.assertEqual(r.returncode,status,log)
                self.assertIn(witness,log)
                if status:
                    self.assertIn('AUDIT-PCM-METADATA',log)
        print('PASS strict measurement negative controls',flush=True)

    def test_publicidad_personal_fades_pair(self):
        root=Path(__file__).resolve().parents[1]
        script=root/'packaging'/'diagnostics'/'publicidad-bloque.py'
        for scenario in ('fundidos-jingle-cuna','fundidos-cuna-jingle','fundidos-archivo',
                         'jingles-tonos-prioridad','duracion-primera-cuna','inmediato-vencido'):
            with self.subTest(scenario=scenario):
                r=subprocess.run([sys.executable,'-u',str(script),scenario],cwd=root,
                    env=dict(os.environ,QT_QPA_PLATFORM='offscreen'),capture_output=True,text=True,errors='replace',timeout=40)
                print(r.stdout+r.stderr,flush=True)
                self.assertEqual(r.returncode,0,r.stdout+r.stderr)
                self.assertIn('PASS escenario',r.stdout)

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


@unittest.skipUnless(sys.platform == 'win32' and os.environ.get('GITHUB_REF_NAME') == 'validar-lab-precarga-mp3-principal',
                     'Explicit Windows diagnostics branch only')
class CombinedCandidateWindowsDiagnostics(unittest.TestCase):
    def test_relay_harness_reports_its_own_exit(self):
        root = Path(__file__).resolve().parents[1]
        script = root / 'packaging' / 'diagnostics' / 'relevo-url-recepcion-pcm.py'
        for mode in ('native', 'split', 'python'):
            with self.subTest(mode=mode):
                p = subprocess.run([sys.executable, '-u', '-X', 'faulthandler', str(script), str(root), mode],
                                   cwd=root, env=dict(os.environ, QT_QPA_PLATFORM='offscreen', PYTHONUTF8='1'),
                                   capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=40)
                print(mode, 'return code', p.returncode, p.stdout, p.stderr, flush=True)
                self.assertEqual(p.returncode, 0, p.stdout + '\n' + p.stderr)
                self.assertIn(mode + ' PASS: URL waits for receiver tone', p.stdout)

    def test_tray_window_suite_reports_its_own_result(self):
        root = Path(__file__).resolve().parents[1]
        env = dict(os.environ, PYTHONUTF8='1')
        env.pop('QT_QPA_PLATFORM', None)
        run = subprocess.run([sys.executable, '-X', 'faulthandler', '-m', 'unittest',
                              'native_audio.test_window_visibility_commands', '-v'],
                             cwd=root, env=env, capture_output=True, text=True,
                             encoding='utf-8', errors='replace', timeout=300)
        print('tray return code', run.returncode, run.stdout, run.stderr, flush=True)
        self.assertEqual(run.returncode, 0, run.stdout + '\n' + run.stderr)
        self.assertIn('Ran ', run.stderr)
