"""Run the first shared programme transition checks on the Windows mixer."""
import os
from pathlib import Path
import subprocess
import sys
import unittest


class SharedProgrammeFadeWindows(unittest.TestCase):
    def test_windows(self):
        self.assertEqual(sys.platform, 'win32')
        self.assertEqual(os.environ.get('RUNNER_ENVIRONMENT'), 'github-hosted')
        root = Path(__file__).resolve().parents[1]
        folder = root / 'packaging/diagnostics'
        cases = [('fundidos-controles.py', []),
                 ('programme-local-shared-fade.py', ['planificador']),
                 ('programme-local-shared-fade.py', ['informativo', '--folder']),
                 ('programme-local-shared-fade.py', ['enlatado', '--folder']),
                 ('publicidad-entrada-fundidos.py', ['publicidad', '--return-to-playlist']),
                 ('publicidad-entrada-fundidos.py', ['publicidad', '--immediate']),
                 ('publicidad-entrada-fundidos.py', ['publicidad', '--fixed-close']),
                 ('publicidad-entrada-fundidos.py', ['publicidad', '--immediate', '--fixed-close'])]
        for probe, extra in cases:
            with self.subTest(probe=probe, extra=extra):
                result = subprocess.run([sys.executable, '-u', str(folder / probe), *extra], cwd=root,
                    env=dict(os.environ, PYTHONUTF8='1', QT_QPA_PLATFORM='offscreen'),
                    capture_output=True, text=True, errors='replace', timeout=45)
                print(result.stdout, result.stderr, flush=True)
                self.assertEqual(result.returncode, 0)


class PlannerDueBeforeLookahead(unittest.TestCase):
    def test_windows(self):
        self.assertEqual(sys.platform, 'win32')
        self.assertEqual(os.environ.get('RUNNER_ENVIRONMENT'), 'github-hosted')
        root=Path(__file__).resolve().parents[1]
        probe=root/'packaging/diagnostics/latency-scheduler-pcm.py'
        for phase in (19,37):
            with self.subTest(phase=phase):
                result=subprocess.run([sys.executable,'-u',str(probe),'--interval','50',
                    '--phase',str(phase),'--hold-preparation-ms','120','--expect-before-preparation'],
                    cwd=root,env=dict(os.environ,PYTHONUTF8='1',QT_QPA_PLATFORM='offscreen'),
                    capture_output=True,text=True,errors='replace',timeout=18)
                print(result.stdout,result.stderr,flush=True)
                self.assertEqual(result.returncode,0)
                self.assertIn('marks_after_due_ms',result.stdout)


class WarmReceiverWindows(unittest.TestCase):
    def test_windows(self):
        self.assertEqual(sys.platform, 'win32')
        self.assertEqual(os.environ.get('RUNNER_ENVIRONMENT'), 'github-hosted')
        root = Path(__file__).resolve().parents[1]
        probe = root / 'packaging/diagnostics/latencia-receptor-continuo.py'
        for phase in (19, 37):
            for extra in (['--previous', '.3', '--control'], ['--previous', '.3', '--shared-take'],
                          ['--previous', '.3', '--late-ingress'],
                          ['--previous', '.3', '--shared-take', '--event-fade', '.10']):
                with self.subTest(phase=phase, extra=extra):
                    result = subprocess.run([sys.executable, '-u', str(probe), '--phase', str(phase), *extra],
                        cwd=root, env=dict(os.environ, PYTHONUTF8='1', QT_QPA_PLATFORM='offscreen'),
                        capture_output=True, text=True, errors='replace', timeout=18)
                    print(result.stdout, result.stderr, flush=True)
                    self.assertEqual(result.returncode, 0)
                    self.assertEqual(result.stdout.count('RECEIVER-TIMING '), 1)


# The isolated workflow invokes this module by its qualified name. Native
# discovery already runs the imported cases, so do not duplicate them there.
def load_tests(loader, tests, _pattern):
    if __name__ != 'native_audio.test_event_recording_windows':
        return tests
    roots = (
        'test_hourly_managers_windows',
        'test_integrated_latency_windows.IntegratedLatencyWindows.test_prepared_short_immediate_has_no_long_hole',
        'test_live_transition_pcm.LiveTransitionPCM.test_hourly_voice_to_long_music_at_zero_overlap_keeps_both_intact',
        'test_live_transition_pcm.LiveTransitionPCM.test_hourly_voice_to_long_music_uses_configured_overlap',
        'test_live_transition_pcm.LiveTransitionPCM.test_pending_bulletin_applies_hourly_overlap_without_stopping_voice',
        'test_live_transition_pcm.LiveTransitionPCM.test_immediate_m3u_100ms_overlap_remains_audible_with_a_cold_first_file',
        'test_live_transition_pcm.LiveTransitionPCM.test_immediate_m3u_b3_cross_is_not_shortened_to_default',
        'test_publicidad_windows.PublicidadWindows.test_bloque_funcional_en_windows',
        'test_immediate_music_handoff',
        'test_remote_event_silence',
    )
    tests.addTests(loader.loadTestsFromNames(['native_audio.' + root for root in roots]))
    return tests
