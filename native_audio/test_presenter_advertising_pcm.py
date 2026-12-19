"""Run the real editor and programme mixer in the established Windows test job."""
from pathlib import Path
import subprocess
import sys
import unittest


@unittest.skipUnless(sys.platform == 'win32', 'Windows native audio build')
class PresenterAdvertisingWindows(unittest.TestCase):
    root = Path(__file__).resolve().parents[1]

    def run_fixture(self, fixture, marker, *args):
        script = self.root / 'packaging' / 'diagnostics' / fixture
        result = subprocess.run([sys.executable, '-u', str(script), *args], cwd=self.root,
                                capture_output=True, text=True, errors='replace', timeout=55)
        print(result.stdout, flush=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(marker, result.stdout)

    def test_choice_is_accessible_with_keyboard_and_preserves_minutes(self):
        self.run_fixture('presenter-advertising-ui.py', 'PASS teclado, nombre accesible y persistencia por franja')

    def test_actual_ads_pcm_without_displacing_programme(self):
        for scenario in ('fits', 'short', 'immediate', 'excluded', 'm3u'):
            with self.subTest(scenario=scenario):
                self.run_fixture('presenter-advertising-pcm.py', 'PASS PCM Presentador por bloque: ' + scenario, scenario)

    def test_hourly_voice_and_ads_still_work_during_planner_pause(self):
        self.run_fixture('presenter-advertising-pcm.py',
                         'PASS PCM pausa Planificador: locucion', 'short', '--planner-paused')
