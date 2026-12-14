"""Run each disposable desktop diagnostic in its own bounded test profile."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
for case in ("relleno", "cuña", "jingle", "presenter"):
    with tempfile.TemporaryDirectory(prefix="srb-ad-test-") as profile:
        d = Path(profile)
        local, roaming = d / "local", d / "roaming"
        local.mkdir()
        roaming.mkdir()
        env = dict(os.environ, LOCALAPPDATA=str(local), APPDATA=str(roaming),
                   QT_QPA_PLATFORM="offscreen", SRB_FADE_CASE=case)
        filename = "publicidad-presenter-check.py" if case == "presenter" else "publicidad-fade-pcm.py"
        print(f"Publicidad: starting case {case}", flush=True)
        code = ("import faulthandler, runpy, sys; "
                "faulthandler.dump_traceback_later(30); "
                "sys.argv.pop(0); runpy.run_path(sys.argv[0], run_name='__main__')")
        subprocess.run([sys.executable, "-u", "-X", "faulthandler", "-c", code,
                        str(HERE / filename), "--profile", "isolated-advertising"],
                       env=env, check=True, timeout=45)
        print(f"Publicidad: finished case {case}", flush=True)
