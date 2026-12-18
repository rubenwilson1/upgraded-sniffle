"""Verify real decoded podcast fades in the hosted Windows build."""
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(sys.platform == 'win32', 'Requires Windows CI audio build')
class PodcastFadesWindows(unittest.TestCase):
    def test_live_and_download_with_feed_fades(self):
        for scenario in ('live-feed','live-global','download-feed'):
            with self.subTest(scenario=scenario):
                run = subprocess.run([sys.executable, '-u', str(ROOT/'packaging/diagnostics/podcast-fades-pcm.py'), scenario],
                                     cwd=ROOT, capture_output=True, text=True, errors='replace', timeout=45)
                print(run.stdout.strip(),flush=True)
                self.assertEqual(run.returncode,0,run.stdout + run.stderr)
                self.assertIn(f'PASS Podcast {scenario}',run.stdout)
