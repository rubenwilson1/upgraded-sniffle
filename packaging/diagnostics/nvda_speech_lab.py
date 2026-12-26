"""Disposable Windows-only NVDA speech observer for synthetic-profile keyboard tests."""
import atexit
import hashlib
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
import urllib.request

_URL = 'https://github.com/nvaccess/nvda/releases/download/release-2026.3.3/nvda_2026.3.3.exe'
_SHA256 = '30825468ff67afa161c7be0ba28560faa5a93a16a99f7e374a0f966612aeeb8e'


class SpeechLab:
    def __init__(self):
        root = Path(tempfile.mkdtemp(prefix='srb-nvda-lab-', dir=os.environ['RUNNER_TEMP']))
        setup, portable = root / 'nvda-setup.exe', root / 'portable'
        self.log = root / 'speech.log'
        with urllib.request.urlopen(_URL, timeout=45) as response, setup.open('wb') as dst:
            while block := response.read(1024 * 1024):
                dst.write(block)
        with setup.open('rb') as exe:
            assert hashlib.file_digest(exe,'sha256').hexdigest()==_SHA256,'GitHub NV Access asset digest mismatch'
        env = {**os.environ, 'SRB_NVDA_SETUP': str(setup)}
        check = ('$s=Get-AuthenticodeSignature -LiteralPath $env:SRB_NVDA_SETUP; '
                 'if ($s.Status -ne "Valid" -or $s.SignerCertificate.Subject -notmatch "NV Access") { exit 1 }')
        subprocess.run(['pwsh', '-NoProfile', '-Command', check], env=env, check=True, timeout=40)
        subprocess.run([str(setup), '--create-portable-silent', f'--portable-path={portable}'],
                       check=True, timeout=120)
        exe = portable / 'nvda.exe'
        self.worker = subprocess.Popen([str(exe), '--minimal', '--disable-addons', '--no-sr-flag',
                                        '--lang=es', '--log-level=12', f'--log-file={self.log}',
                                        f'--config-path={root / "settings"}'])
        def close():
            if self.worker.poll() is None:
                self.worker.terminate()
        atexit.register(close)
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and not self.log.is_file():
            time.sleep(.25)
        if not self.log.is_file():
            raise RuntimeError(f'NVDA no creó un log; salida={self.worker.poll()}')
        time.sleep(2)
        print('NVDA portátil 2026.3.3 inició el registro de voz, sin complementos.', flush=True)

    def mark(self):
        return self.log.stat().st_size

    def verify(self, start, expected, excluded=None):
        return verify(self.log,start,expected,excluded)


def speech_since(log,start):
    with log.open('rb') as f:
        f.seek(start)
        fragment=f.read().decode('utf-8',errors='replace')
    lines=[line.split('Speaking ',1)[1] for line in fragment.splitlines() if 'Speaking ' in line]
    return lines,len(fragment)


def contains(line,name):
    return re.search(r"['\"]"+re.escape(name)+r"['\"]",line) is not None


def verify(log,start,expected,excluded=None,required=True):
    lines,count=speech_since(log,start)
    relevant=[line for line in lines if contains(line,expected) or (excluded and contains(line,excluded))]
    found=any(contains(line,expected) for line in lines)
    print('NVDA-SPEECH',expected,relevant,flush=True)
    if not found: print('NVDA-TRACE-MISSING',repr(expected),lines[-8:],'bytes',count,flush=True)
    if required:assert found,(expected,len(lines))
    assert not excluded or not any(contains(line,excluded) for line in lines),(excluded,relevant)
    return found
