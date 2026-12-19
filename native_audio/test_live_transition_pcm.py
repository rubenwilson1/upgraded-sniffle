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

    def test_manual_player_switch_respects_outgoing_folder_fade_both_directions(self):
        for direction in ("principal-sintonias", "sintonias-principal"):
            with self.subTest(direction=direction):
                data = self.run_lab("manual-player-switch-pcm.py", [direction, "150", "folder"])
                self.assertTrue(data['decoder_delay_applied'], data)
                self.assertEqual(data['gap_ms'],0,data)
                self.assertGreaterEqual(data['overlap_ms'],160,data)
                self.assertGreaterEqual(data['outgoing_ramp_ms'],170,data)

    def test_immediate_m3u_music_enters_during_configured_fade(self):
        data = self.run_lab("latency-event-bridges.py", ["folder", "150"], SRB_FIXTURE_EVENT_IMMEDIATE="1",
                            SRB_FIXTURE_PLANNER_FADE=".4", SRB_FIXTURE_EVENT_M3U="1", SRB_FIXTURE_M3U_PRINCIPAL="1")
        self.assertLess(data['audible_gaps_ms'][0],-160,data)
        self.assertTrue(any('preparar-audio-local' in path[1] and path[0] == 'event.wav' for path in data['opens']),data)
