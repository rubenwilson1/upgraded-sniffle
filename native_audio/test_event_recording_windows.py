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


@unittest.skipUnless(sys.platform == 'win32' and os.environ.get('GITHUB_ACTIONS') == 'true'
                     and os.environ.get('RUNNER_ENVIRONMENT') == 'github-hosted',
                     'Disposable Windows CI only')
class TrayConsumerPriority(unittest.TestCase):
    def test_native_pipe_priority_changes_without_reopen(self):
        proc = subprocess.run([sys.executable,'-m','unittest','native_audio.test_pipe',
            'native_audio.test_audio_thread_priority','-v'],capture_output=True,text=True,timeout=35)
        self.assertEqual(proc.returncode,0,proc.stdout+'\n'+proc.stderr)
        self.assertIn('test_priority_toggle_preserves_worker_pcm_and_handle',proc.stderr)
        print(proc.stderr.strip(),flush=True)

    def test_restore_actual_tray_paired_under_pressure(self):
        root=Path(__file__).resolve().parents[1]
        script=root/'packaging'/'diagnostics'/'tray-consumer-priority.py'
        for case,extra,order in (('bandeja',(),(False,True)),
                                  ('bandeja-max',('--dense-list',),(True,False))):
            for priority in order:
                with self.subTest(case=case,priority=priority):
                    args=('--consumer-mmcss',) if priority else ()
                    result=subprocess.run([sys.executable,'-u',str(script),case,'--mmcss',
                        '--procesor','--carga',*args,*extra],cwd=root,
                        env=dict(os.environ,QT_QPA_PLATFORM='windows'),capture_output=True,
                        text=True,errors='replace',timeout=46)
                    self.assertEqual(result.returncode,0,result.stdout+'\n'+result.stderr)
                    row=next(line for line in result.stdout.splitlines() if line.startswith('SRB-UI-PCM '+case+' '))
                    print('TRAY-CONSUMER-CASE',priority,row,flush=True)

    def test_tray_icon_activation_with_shipping_wav_codecs_and_remote_receiver(self):
        root=Path(__file__).resolve().parents[1]
        script=root/'packaging'/'diagnostics'/'tray-consumer-priority.py'
        for priority in (False,True):
            with self.subTest(priority=priority):
                args=('--consumer-mmcss',) if priority else ()
                proc=subprocess.run([sys.executable,'-u',str(script),'bandeja-max','--mmcss','--procesor',
                    '--carga','--dense-list','--real-sinks','--os-speech','--restore-method','action',*args],
                    cwd=root,env=dict(os.environ,QT_QPA_PLATFORM='windows'),capture_output=True,
                    text=True,errors='replace',timeout=75)
                self.assertEqual(proc.returncode,0,proc.stdout+'\n'+proc.stderr)
                for fmt in ('wav','mp3','aac'):
                    self.assertIn('TRAY-REAL-DESTINATION '+fmt+' ',proc.stdout)
                print('TRAY-ICON-REAL-SINKS',priority,proc.stdout.strip(),flush=True)

    def test_native_playback_distinguishes_transport_gap_from_shared_hook_stall(self):
        root=Path(__file__).resolve().parents[1]
        script=root/'packaging'/'diagnostics'/'tray-native-playback-pause.py'
        for case in ('remote-gap','native-freeze','python-hook-freeze',
                     'python-procesor-freeze','native-procesor-freeze'):
            with self.subTest(case=case):
                proc=subprocess.run([sys.executable,'-u',str(script),case,'--mmcss'],cwd=root,
                    capture_output=True,text=True,errors='replace',timeout=36)
                self.assertEqual(proc.returncode,0,proc.stdout+'\n'+proc.stderr)
                self.assertEqual(proc.stdout.count('SRB-TRAY-PAUSE'),3)
                if case=='native-procesor-freeze':
                    self.assertIn('pcm_bitwise_equal_frames=32768',proc.stdout)
                print(proc.stdout.strip(),flush=True)

    def test_native_procesor_hot_snapshots(self):
        root=Path(__file__).resolve().parents[1]
        proc=subprocess.run([sys.executable,'-m','unittest','-v',
            'native_audio.test_native_procesor_snapshot_lab'],cwd=root,
            capture_output=True,text=True,errors='replace',timeout=36)
        self.assertEqual(proc.returncode,0,proc.stdout+'\n'+proc.stderr)
        self.assertIn('Ran 2 tests',proc.stderr)
        print(proc.stderr.strip(),flush=True)
