"""Compare listening output of MP3 and the AAC+ menu option in an installed build."""
import array
import concurrent.futures
import hashlib
import http.client
import json
import math
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import wave
import unittest
import urllib.request

RATE = 44100
TONE = 997
CASES = [('mp3', 'MP3', 128), ('aac16', 'AAC+', 16), ('aac32', 'AAC+', 32), ('aac64', 'AAC+', 64), ('aac128', 'AAC+', 128), ('aac320', 'AAC+', 320)]

def tone_profile(profile):
    profile.mkdir(parents=True, exist_ok=True)
    tone_path = profile / 'test-tone.wav'
    with wave.open(str(tone_path), 'wb') as out:
        out.setparams((2, 2, RATE, 0, 'NONE', 'not compressed'))
        block = array.array('h')
        for i in range(RATE):
            sample = round(6000 * math.sin(math.tau * TONE * i / RATE))
            block.extend((sample, sample))
        for _ in range(90):
            out.writeframesraw(block.tobytes())
    return tone_path

def inspect(ff, data, kind):
    cmd = [str(ff), '-nostdin', '-hide_banner', '-loglevel', 'info', '-f', kind, '-i', 'pipe:0', '-ac', '1', '-ar', str(RATE), '-f', 's16le', 'pipe:1']
    decoded = subprocess.run(cmd, input=data, capture_output=True, timeout=15)
    samples = array.array('h')
    samples.frombytes(decoded.stdout)
    info = next((line.strip() for line in decoded.stderr.decode(errors='replace').splitlines() if 'Stream #0:0: Audio:' in line), '')
    if len(samples) < RATE // 6:
        return {'bytes':len(data), 'samples':len(samples), 'info':info, 'tone':False}
    window = samples[-min(len(samples), RATE):]
    energy = sum(int(x) * int(x) for x in window)
    re = sum(x * math.cos(math.tau * TONE * i / RATE) for i, x in enumerate(window))
    im = sum(x * math.sin(math.tau * TONE * i / RATE) for i, x in enumerate(window))
    share = 2 * (re * re + im * im) / (max(1, energy) * len(window))
    rms = math.sqrt(energy / len(window)) / 32768
    return {'bytes':len(data), 'samples':len(samples), 'info':info, 'rms':round(rms, 5), 'tone_share':round(share, 4), 'tone':rms > .0001 and share > .60}

def listen(port, ff, case):
    name, codec, rate = case
    wanted = max(2048, rate * 1000 // 8 * 2)
    end = time.monotonic() + 54
    payload = bytearray()
    detail = 'no connection attempted'
    mime = None
    status = None
    while time.monotonic() < end and not payload:
        conn = http.client.HTTPConnection('127.0.0.1', port, timeout=8)
        try:
            conn.request('GET', '/' + name)
            response = conn.getresponse()
            status, mime = response.status, response.getheader('Content-Type')
            if response.status == 200:
                while len(payload) < wanted and time.monotonic() < end:
                    data = response.read1(min(4096, wanted - len(payload)))
                    if not data:
                        break
                    payload.extend(data)
        except (OSError, http.client.HTTPException) as err:
            detail = repr(err)
        finally:
            conn.close()
        if not payload:
            time.sleep(.25)
    ans = inspect(ff, bytes(payload), 'mp3' if codec == 'MP3' else 'aac') if payload else {'bytes':0, 'tone':False, 'detail':detail}
    return name, {'status':status, 'mime':mime, **ans}

def run(app):
    ff = next((p for p in (app/'ffmpeg.exe', app/'_internal'/'ffmpeg.exe') if p.is_file()), None)
    if ff is None:
        raise RuntimeError('The installer did not contain its expected FFmpeg')
    with ff.open('rb') as stream:
        print('FFmpeg SHA256:', hashlib.file_digest(stream, 'sha256').hexdigest(), flush=True)
    subprocess.run([str(ff), '-hide_banner', '-version'], check=True)
    with tempfile.TemporaryDirectory(prefix='srb-aac-check-') as tmp:
        local = Path(tmp) / 'local'
        roaming = Path(tmp) / 'roaming'
        roaming.mkdir()
        profile = local / 'ServiciosRadioBroadcaster' / 'perfiles' / 'AacCheck'
        wav = tone_profile(profile)
        # Exact command construction used by the shipped encoder, independent of the app's audio device.
        for name, codec, kbps in CASES:
            kind = 'mp3' if codec == 'MP3' else 'aac'
            cmd = [str(ff), '-nostdin', '-hide_banner', '-loglevel', 'error', '-f', 's16le', '-ar', str(RATE), '-ac', '2', '-i', 'pipe:0', '-ac', '2', '-c:a', 'libmp3lame' if kind == 'mp3' else 'aac', '-b:a', str(kbps)+'k', '-f', 'mp3' if kind == 'mp3' else 'adts', 'pipe:1']
            with wave.open(str(wav), 'rb') as f:
                enc = subprocess.run(cmd, input=f.readframes(RATE * 2), capture_output=True, timeout=15)
            result = inspect(ff, enc.stdout, kind) if enc.stdout else {'bytes':0, 'tone':False}
            print('PACKAGED FFMPEG', name, json.dumps({'encode_exit':enc.returncode, 'encode_stderr':enc.stderr.decode(errors='replace'), **result}), flush=True)
        # Now exercise source, mixer, encoder, source connection, and integrated listener in the actual installed GUI app.
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 0))
            port = probe.getsockname()[1]
        encoders = [dict(id=name, name=name, server_type='Servidor Integrado', host='127.0.0.1', port=port, mount='/'+name,
                         integrated_bind_host='127.0.0.1', codec=codec, bitrate=kbps, sample_rate=RATE, channels=2,
                         processed=True, send_metadata=False, auto_connect=True) for name, codec, kbps in CASES]
        (profile/'encoders_config.json').write_text(json.dumps(encoders), encoding='utf-8')
        (profile/'radio_config.json').write_text(json.dumps({'playlist':[str(wav)], 'system':{'playlist_autoplay':True, 'development_updates':False}}), encoding='utf-8')
        env = dict(os.environ, LOCALAPPDATA=str(local), APPDATA=str(roaming))
        proc = subprocess.Popen([str(app/'ServiciosRadioBroadcaster.exe'), '--profile', 'AacCheck'], cwd=app, env=env)
        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=len(CASES)) as workers:
                through_app = dict(workers.map(lambda case: listen(port, ff, case), CASES))
            for name, result in through_app.items():
                print('PACKAGED APP', name, json.dumps(result), flush=True)
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=10)
            for log in local.rglob('error*.log'):
                print(log.read_text(errors='replace')[-4500:], flush=True)
        if not through_app['mp3']['tone']:
            print('INCONCLUSIVE: MP3 positive control lacks the known input tone.', flush=True)
            return 2
        primary = [through_app[k]['tone'] for k in ('aac32','aac64','aac128')]
        if not all(primary):
            print('REPRODUCED AAC-SPECIFIC FAILURE: MP3 positive control has the tone; at least one reported AAC setting failed.', flush=True)
            return 3
        print('NO REPRODUCTION: installed app delivered the known tone at all three reported AAC settings.', flush=True)
    return 0

@unittest.skipUnless(sys.platform == 'win32' and os.environ.get('RUNNER_ENVIRONMENT') == 'github-hosted' and os.environ.get('GITHUB_REF_NAME') == 'ensayo-aac-paquete-windows', 'disposable Windows diagnostic branch only')
class PackagedWindowsEncoderDiagnostic(unittest.TestCase):
    def test_existing_485(self):
        with tempfile.TemporaryDirectory(prefix='srb485-installed-') as tmp:
            root = Path(tmp)
            installer, app = root/'srb-485.exe', root/'app'
            url = 'https://github.com/rubenwilson1/ServiciosRadioBroadcaster-Updates/releases/download/v1.70.485-dev/ServiciosRadioBroadcaster_Setup_DEV.exe'
            with urllib.request.urlopen(url, timeout=75) as stream, installer.open('wb') as out:
                while block := stream.read(1024*1024):
                    out.write(block)
            with installer.open('rb') as stream:
                self.assertEqual(hashlib.file_digest(stream, 'sha256').hexdigest(), 'be17148c678904a4df754728ed2d149462584c6c1478ce09e83ed7558363ce2d')
            subprocess.run([str(installer), '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/NOICONS', '/DIR='+str(app)], check=True, timeout=180)
            build = json.loads((app/'build_info.json').read_text(encoding='utf-8-sig'))
            self.assertEqual(build['version'], '1.70.485-dev')
            self.assertEqual(build['commit'], '81d606ef2618934784b00a162cfb4a277895abb5')
            print('Confirmed exact installed build:', build['version'], build['commit'], flush=True)
            self.assertEqual(run(app), 0)

if __name__ == '__main__':
    sys.exit(run(Path(sys.argv[1]).resolve()))
