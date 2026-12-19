"""Exercise the actual M3U continuation, announcer and encoded audio mix."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


@unittest.skipUnless(sys.platform == "win32", "Windows native audio build")
class PresenterM3UWindows(unittest.TestCase):
    def test_pause_return_between_bulletin_and_m3u_music_keeps_event_lock(self):
        root = Path(__file__).resolve().parents[1]
        script = root / "packaging/diagnostics/presenter-pause-return-pcm.py"
        with tempfile.TemporaryDirectory(prefix="srb-m3u-voice-") as isolated:
            home = Path(isolated)
            local = home / "local"
            roaming = home / "roaming"
            local.mkdir(); roaming.mkdir()
            env = dict(os.environ, LOCALAPPDATA=str(local), APPDATA=str(roaming))
            run = subprocess.run([sys.executable, "-u", str(script), "--m3u"], cwd=root, env=env,
                                 capture_output=True, text=True, errors="replace", timeout=50)
        print(run.stdout, flush=True)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("PASS M3U pause return without overlap", run.stdout)
