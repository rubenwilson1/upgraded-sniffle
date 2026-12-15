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

LOADER_FAILURE = 0xC000007B

def probe(exe):
    # No args: the shipped helper (no --startup-selftest) reports usage (rc=2);
    # a 0xC000007B loader failure surfaces as the NTSTATUS exit code instead.
    try:
        run = subprocess.run([str(exe)], capture_output=True, timeout=15)
        return run.returncode, (run.stdout or run.stderr or b'').strip()[:120]
    except subprocess.TimeoutExpired:
        return 'started-and-waiting', b''

def verdict(code):
    if code in (LOADER_FAILURE, LOADER_FAILURE - 2 ** 32):
        return 'loader-0xc000007b'
    return 'process-started'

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
        helpers = list(app.rglob('VSTBridge32.exe'))
        assert helpers, 'installed VSTBridge32.exe not found'
        helper = helpers[0]
        print('Install layout: helper at', helper.relative_to(app), flush=True)
        runtime_found = {name: [str(q.relative_to(app)) for q in app.rglob(name)] for name in RUNTIME}
        runtime_found = {k: v for k, v in runtime_found.items() if v}
        print('Runtime DLLs in layout:', runtime_found, flush=True)
        code, msg = probe(helper)
        print(f'A) installed-layout shipped helper: {verdict(code)} rc={code} out={msg!r}', flush=True)
        shadow = tmp / 'shadow'
        shadow.mkdir()
        shutil.copy2(helper, shadow)
        copied = []
        for name, places in runtime_found.items():
            shutil.copy2(app / places[0], shadow)
            copied.append(name)
        code2, msg2 = probe(shadow / 'VSTBridge32.exe')
        print(f'B) shipped helper + app runtime DLLs beside it ({len(copied)}): {verdict(code2)} rc={code2} out={msg2!r}', flush=True)
        print('RESULT', verdict(code), verdict(code2), flush=True)

import os
if __name__ == '__main__':
    main()
