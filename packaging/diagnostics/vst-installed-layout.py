"""Checks the shipped x86 VST helper in its real 495 install layout, and the same
binary isolated next to the app's 64-bit runtime DLLs (loader shadowing probe)."""
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import urllib.request

URL = 'https://github.com/rubenwilson1/ServiciosRadioBroadcaster-Updates/releases/download/v1.70.495-dev/ServiciosRadioBroadcaster_Setup_DEV.exe'
SHA256 = '7c07cd78a247e0f68e06a0062c48797453332aaa902563dc914dee70fcef7b95'
RUNTIME = ('VCRUNTIME140.dll', 'VCRUNTIME140_1.dll', 'MSVCP140.dll', 'MSVCP140_1.dll', 'MSVCP140_2.dll')

def selftest(exe):
    run = subprocess.run([str(exe), '--startup-selftest'], capture_output=True, timeout=15)
    return run.returncode, (run.stdout or run.stderr or b'').strip()[:120]

def main():
    if sys.platform != 'win32' or os.getenv('RUNNER_ENVIRONMENT') != 'github-hosted':
        raise SystemExit('Isolated Windows CI only')
    with tempfile.TemporaryDirectory(prefix='srb-vst-layout-') as tmp:
        tmp = Path(tmp)
        installer = tmp / 'setup.exe'
        with urllib.request.urlopen(URL, timeout=90) as response, installer.open('wb') as out:
            shutil.copyfileobj(response, out)
        assert hashlib.file_digest(installer.open('rb'), 'sha256').hexdigest() == SHA256
        app = tmp / 'app'
        subprocess.run([str(installer), '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/NOICONS', '/DIR=' + str(app)], check=True, timeout=180)
        candidates = [p for p in (app / 'VSTBridge32.exe', app / '_internal' / 'VSTBridge32.exe') if p.is_file()]
        assert candidates, 'installed VSTBridge32.exe not found'
        helper = candidates[0]
        code, msg = selftest(helper)
        print(f'A) installed-layout shipped helper: rc={code} out={msg!r}', flush=True)
        probe = tmp / 'shadow'
        probe.mkdir()
        shutil.copy2(helper, probe)
        found = []
        for name in RUNTIME:
            for base in (helper.parent, helper.parent.parent):
                src = base / name
                if src.is_file():
                    shutil.copy2(src, probe)
                    found.append(name)
                    break
        code2, msg2 = selftest(probe / 'VSTBridge32.exe')
        print(f'B) shipped helper + app 64-bit runtime beside it ({len(found)} DLLs): rc={code2} out={msg2!r}', flush=True)
        print('RESULT', 'A-ok' if code == 0 and msg == b'VST host ready (x86)' else 'A-fail',
              'B-ok' if code2 == 0 and msg2 == b'VST host ready (x86)' else 'B-fail', flush=True)

import os
if __name__ == '__main__':
    main()
