"""Measure actual overlap after the same UI/scheduler paths, on Windows CI."""
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest


@unittest.skipUnless(sys.platform == "win32", "Windows native audio build")
class LiveTransitionPCM(unittest.TestCase):
    def run_lab(self, script, args, **options):
        root = Path(__file__).resolve().parents[1]
        run = subprocess.run([sys.executable, "-u", str(root / "packaging/diagnostics" / script), *args],
                             cwd=root, env=dict(os.environ, **options), capture_output=True,
                             text=True, errors="replace", timeout=50)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        data = json.loads(run.stdout.strip().splitlines()[-1])
        print(json.dumps(data), flush=True)
        return data

    def test_manual_principal_switch_keeps_the_outgoing_folder_fade(self):
        data = self.run_lab("manual-player-switch-pcm.py", ["principal-principal", "0", "folder"])
        self.assertEqual(data['gap_ms'], 0, data)
        self.assertGreaterEqual(data['overlap_ms'], 160, data)
        self.assertGreaterEqual(data['outgoing_ramp_ms'], 170, data)

    def test_cart_fades_repeat_and_mic_attenuator_in_real_encoder_pcm(self):
        for mode in ('native', 'fallback'):
            with self.subTest(mode=mode):
                data = self.run_lab('cartuchera-sintonias-pcm.py', [mode], QT_QPA_PLATFORM='offscreen')
                self.assertEqual(data['proof'], 'cartuchera-independiente')
                self.assertEqual(data['mode'], mode)
                self.assertTrue(data['repeat_stop_fades'])

    def test_immediate_m3u_music_enters_during_configured_fade(self):
        data = self.run_lab("latency-event-bridges.py", ["folder", "150"], SRB_FIXTURE_EVENT_IMMEDIATE="1",
                            SRB_FIXTURE_PLANNER_FADE=".4", SRB_FIXTURE_EVENT_M3U="1", SRB_FIXTURE_M3U_PRINCIPAL="1")
        self.assertLess(data['audible_gaps_ms'][0],-160,data)
        self.assertIn('event.wav', data['prepared_pcm_used'], data)

    def test_immediate_m3u_100ms_overlap_remains_audible_with_a_cold_first_file(self):
        data = self.run_lab('latency-event-bridges.py', ['folder','150'], SRB_FIXTURE_EVENT_IMMEDIATE='1',
            SRB_FIXTURE_PLANNER_FADE='.10', SRB_FIXTURE_EVENT_M3U='1', SRB_FIXTURE_M3U_PRINCIPAL='1',
            SRB_FIXTURE_EVENT_COLD='1', SRB_FIXTURE_FINE_OVERLAP='1')
        self.assertIn('event.wav',data['prepared_pcm_used'],data)
        self.assertEqual(data['pcm_gate_arms'],[True],data)
        self.assertTrue(96 <= data['fine_overlap_ms']['0.003'] <= 105,data)
        self.assertTrue(94 <= data['fine_overlap_ms']['0.01'] <= 104,data)
        self.assertGreaterEqual(data['fine_overlap_ms']['0.08'],65,data)

    def test_immediate_m3u_b3_cross_is_not_shortened_to_default(self):
        data = self.run_lab('latency-event-bridges.py', ['folder','150'], SRB_FIXTURE_EVENT_IMMEDIATE='1',
            SRB_FIXTURE_PLANNER_FADE='1.0', SRB_FIXTURE_EVENT_M3U='1', SRB_FIXTURE_M3U_PRINCIPAL='1',
            SRB_FIXTURE_EVENT_COLD='1', SRB_FIXTURE_FINE_OVERLAP='1')
        self.assertIn('event.wav',data['prepared_pcm_used'],data)
        self.assertTrue(920 <= data['fine_overlap_ms']['0.01'] <= 1020,data)
        self.assertGreaterEqual(data['fine_overlap_ms']['0.08'],680,data)

    def test_inherited_overlap_uses_folder_window_with_the_same_audio(self):
        data = self.run_lab('latency-event-bridges.py', ['folder','150'], SRB_FIXTURE_EVENT_IMMEDIATE='1',
            SRB_FIXTURE_EVENT_M3U='1', SRB_FIXTURE_M3U_PRINCIPAL='1', SRB_FIXTURE_EVENT_COLD='1',
            SRB_FIXTURE_FINE_OVERLAP='1')
        self.assertIn('event.wav',data['prepared_pcm_used'],data)
        self.assertTrue(215 <= data['fine_overlap_ms']['0.003'] <= 260,data)

    def test_hourly_voice_to_long_music_uses_configured_overlap(self):
        data = self.run_lab('latency-event-bridges.py', ['hora-sola','150'], SRB_FIXTURE_LONG_RETURN='1',
                            SRB_FIXTURE_HOUR_BLEND='.10', SRB_FIXTURE_FINE_OVERLAP='1')
        self.assertIn('music-next.wav',data['prepared_pcm_used'],data)
        self.assertEqual(data['plays'][0][2],[0.0,.10,.10],data)
        self.assertGreaterEqual(data['voice_tail_rms_ratio'],.90,data)
        self.assertEqual(data['pcm_gate_arms'],[True],data)
        self.assertTrue(96 <= data['fine_overlap_ms']['0.003'] <= 105,data)
        self.assertGreaterEqual(data['fine_overlap_ms']['0.08'],60,data)

    def test_hourly_voice_to_long_music_at_zero_overlap_keeps_both_intact(self):
        data = self.run_lab('latency-event-bridges.py', ['hora-sola','150'], SRB_FIXTURE_LONG_RETURN='1',
                            SRB_FIXTURE_HOUR_BLEND='0', SRB_FIXTURE_FINE_OVERLAP='1')
        self.assertIn('music-next.wav',data['prepared_pcm_used'],data)
        self.assertGreaterEqual(data['voice_tail_rms_ratio'],.90,data)
        self.assertEqual(data['pcm_gate_arms'],[True],data)
        self.assertLessEqual(data['fine_overlap_ms']['0.003'],5,data)
        self.assertLessEqual(abs(data['audible_gaps_ms'][0]),10,data)

    def test_pending_bulletin_applies_hourly_overlap_without_stopping_voice(self):
        data = self.run_lab('latency-event-bridges.py', ['hora','150'], SRB_FIXTURE_LONG_RETURN='1',
                            SRB_FIXTURE_HOUR_BLEND='.10', SRB_FIXTURE_BULLETIN='1', SRB_FIXTURE_FINE_OVERLAP='1')
        self.assertEqual(data['plays'][1][0],'event.wav',data)
        self.assertEqual(data['pcm_gate_arms'],[True],data)
        self.assertGreaterEqual(data['voice_tail_rms_ratio'],.90,data)
        self.assertTrue(96 <= data['fine_overlap_ms']['0.003'] <= 105,data)

    def test_folder_settings_and_protected_music_cue_share_the_same_path(self):
        common = ['principal', '--duration', '8', '--out', '1', '--overlap', '1',
                  '--folder-type', 'Indicativo', '--folder-subdir', '--global-five']
        # A 5 s global setting is overridden by this folder's 1 s release.
        # The cue chooses the first sample of the next item, not its gain ramp.
        for floor, expected, measured in (('5.70', ['--expect-marked-advance', '.35'], 2150),
                                          ('5.93', ['--expect-marked-advance', '.20'], 2000),
                                          ('6.05', ['--expect-eof'], 0)):
            with self.subTest(floor=floor):
                data = self.run_lab('latency-playlist-pcm.py', [*common, '--music-cue', '6.20',
                                                               '--cue-floor', floor, '--emit-json', *expected])
                self.assertLessEqual(abs(data['nominal_overlap_ms'] - measured), 2, data)
                self.assertEqual(data['outgoing_settings'][:3], [0., 1., 1.], data)
                self.assertTrue(880 <= data['outgoing_ramp_ms'] <= 1040, data)
        control = self.run_lab('latency-playlist-pcm.py', [*common, '--expect-unmarked-lead', '1', '--emit-json'])
        self.assertEqual(control['outgoing_settings'][:3], [0., 1., 1.], control)

    def test_m3u_that_waits_for_end_does_not_acquire_a_crossfade(self):
        data = self.run_lab('latency-event-bridges.py', ['folder','150'], SRB_FIXTURE_PLANNER_FADE='.1',
                            SRB_FIXTURE_EVENT_M3U='1', SRB_FIXTURE_M3U_PRINCIPAL='1',SRB_FIXTURE_FINE_OVERLAP='1')
        self.assertEqual(data['pcm_gate_arms'],[],data)
        self.assertLessEqual(data['fine_overlap_ms']['0.003'],6,data)
