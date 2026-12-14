"""Headless production-loop comparison, confined to the synthetic Windows branch."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

@unittest.skipUnless(sys.platform == "win32" and os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted" and os.environ.get("GITHUB_REF_NAME") == "ensayo-cruce-principal-windows", "Windows diagnostic branch only")
class PrincipalHandoffWindows(unittest.TestCase):
    def test_capture_against_baseline(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory(prefix="srb-handoff-deps-") as deps:
            subprocess.run([sys.executable, "-m", "pip", "install", "--target", deps, "-r", str(root / "requirements.txt")], check=True, timeout=260)
            cases = {}
            for delay in (0., .22, .45, .70, .95):
                for baseline in (True, False):
                    with tempfile.TemporaryDirectory(prefix="srb-handoff-audio-") as tmp:
                        app = Path(tmp) / "profile"
                        app.mkdir()
                        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", OPENBLAS_NUM_THREADS="1", PYTHONUTF8="1",
                                   FIRST_OPEN_DELAY=str(delay), TEST_BASELINE=str(int(baseline)), PYTHONPATH=deps,
                                   LOCALAPPDATA=str(app), APPDATA=str(app))
                        result = subprocess.run([sys.executable, str(root / "packaging/diagnostics/principal-handoff-capture.py"), "Principal", "0.5", tmp],
                                                cwd=tmp, env=env, capture_output=True, text=True, timeout=45)
                        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                        line = next((line for line in result.stdout.splitlines() if line.startswith("STAGES ")), None)
                        self.assertIsNotNone(line, result.stdout + result.stderr)
                        print(line, flush=True)
                        val = json.loads(line[7:])
                        self.assertEqual(val["slow_opens"], int(delay > 0))
                        cases[delay, baseline] = val
            for delay in (0., .22):
                self.assertLessEqual(abs(cases[delay, False]["ahead_of_mix_out_fade_ms"]), 85., cases)
            for delay in (0., .22, .45, .70, .95):
                prior, new = cases[delay, True]["gap_vs_eof_ms"], cases[delay, False]["gap_vs_eof_ms"]
                self.assertLessEqual(max(0., new), max(0., prior) + 85., cases)
