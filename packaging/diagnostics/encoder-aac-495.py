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
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import urllib.request

RATE = 44100
TONE = 997
CASES = [('mp3', 'MP3', 128), ('aac32', 'AAC+', 32), ('aac64', 'AAC+', 64), ('aac128', 'AAC+', 128)]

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

def representative_clients(port):
    from playwright.sync_api import sync_playwright
    # Same-origin test page and a streaming relay. The relay changes only MIME in
    # the comparison case, preserves audio bytes, and binds solely to loopback.
    class Relay(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == '/':
                self.send_response(200); self.send_header('Content-Type', 'text/html'); self.end_headers()
                self.wfile.write(b'<!doctype html><title>Isolated audio check</title>'); return
            if self.path not in ('/mp3', '/aac32', '/aac64', '/aac128', '/aac32-standard-mime', '/aac64-standard-mime'):
                self.send_error(404); return
            conn = http.client.HTTPConnection('127.0.0.1', port, timeout=8)
            try:
                override = self.path.endswith('-standard-mime')
                upstream = self.path.removesuffix('-standard-mime')
                if self.headers.get('Icy-MetaData') == '1':
                    print('EDGE requested ICY metadata', self.path, flush=True)
                started = time.monotonic()
                conn.request('GET', upstream)
                response = conn.getresponse()
                self.send_response(response.status)
                self.send_header('Content-Type', 'audio/aac' if override else response.getheader('Content-Type', 'application/octet-stream'))
                self.end_headers()
                total = 0
                while block := response.read1(4096):
                    if total == 0:
                        print('EDGE RELAY first_bytes', self.path, round(time.monotonic() - started, 3), len(block), flush=True)
                    total += len(block)
                    self.wfile.write(block)
                    self.wfile.flush()
                print('EDGE RELAY end', self.path, round(time.monotonic() - started, 3), total, flush=True)
            except (OSError, http.client.HTTPException):
                pass
            finally:
                conn.close()
        def log_message(self, *args):
            pass
    class Server(ThreadingHTTPServer):
        daemon_threads = True
    report = {}
    with Server(('127.0.0.1', 0), Relay) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        with sync_playwright() as p:
            browser = p.chromium.launch(channel='msedge', args=['--autoplay-policy=no-user-gesture-required'])
            page = browser.new_page()
            try:
                page.goto(f'http://127.0.0.1:{server.server_port}/')
                # Reversed order on the second pass to avoid attaching the result to one startup phase.
                for path in ['/mp3', '/aac32', '/aac32-standard-mime', '/aac64', '/aac32-standard-mime', '/aac32']:
                    result = page.evaluate('''async path => {
                        const audio = new Audio(path);
                        const start = performance.now();
                        const seen = {};
                        for (const type of ['loadedmetadata','canplay','playing','waiting','stalled']) {
                          audio.addEventListener(type,()=>{ if (!(type in seen)) seen[type]=Math.round(performance.now()-start); });
                        }
                        const can = [audio.canPlayType('audio/aacp'), audio.canPlayType('audio/aac')];
                        const ctx = new AudioContext();
                        const src = ctx.createMediaElementSource(audio);
                        const analyser = ctx.createAnalyser(); analyser.fftSize = 8192;
                        const mute = ctx.createGain(); mute.gain.value = 0;
                        src.connect(analyser).connect(mute).connect(ctx.destination);
                        const status = await Promise.race([
                          Promise.all([ctx.resume(), audio.play()]).then(()=>'playing').catch(e=>String(e)),
                          new Promise(r=>setTimeout(()=>r('timeout'),16000))]);
                        if(status === 'playing') await new Promise(r=>setTimeout(r,750));
                        const spectrum = new Float32Array(analyser.frequencyBinCount);
                        analyser.getFloatFrequencyData(spectrum);
                        let peak = 0;
                        for(let i=1;i<spectrum.length;i++) if(spectrum[i]>spectrum[peak]) peak=i;
                        const peakDb = Number.isFinite(spectrum[peak]) ? spectrum[peak] : null;
                        const result={status, can, seconds: audio.currentTime, error: audio.error?.message, seen,
                                      frequency: peak * ctx.sampleRate / analyser.fftSize, peakDb};
                        audio.pause(); audio.removeAttribute('src'); audio.load(); await ctx.close();
                        return result;
                    }''', path)
                    report.setdefault(path, []).append(result)
                    print('EDGE HTML AUDIO', path, json.dumps(result), flush=True)
            finally:
                browser.close()
                server.shutdown()
    return report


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
        with wave.open(str(wav), 'rb') as source:
            print('PCM INPUT', source.getparams(), 'tone_Hz', TONE, 'peak', 6000, flush=True)
        offline = {}
        # Exact command construction used by the shipped encoder, independent of the app's audio device.
        for name, codec, kbps in CASES:
            kind = 'mp3' if codec == 'MP3' else 'aac'
            cmd = [str(ff), '-nostdin', '-hide_banner', '-loglevel', 'error', '-f', 's16le', '-ar', str(RATE), '-ac', '2', '-i', 'pipe:0', '-ac', '2', '-c:a', 'libmp3lame' if kind == 'mp3' else 'aac', '-b:a', str(kbps)+'k', '-f', 'mp3' if kind == 'mp3' else 'adts', 'pipe:1']
            with wave.open(str(wav), 'rb') as f:
                enc = subprocess.run(cmd, input=f.readframes(RATE * 2), capture_output=True, timeout=15)
            result = inspect(ff, enc.stdout, kind) if enc.stdout else {'bytes':0, 'tone':False}
            offline[name] = result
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
            representative_clients(port)
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=10)
            for log in local.rglob('error*.log'):
                print(log.read_text(errors='replace')[-4500:], flush=True)
        if not through_app['mp3']['tone']:
            print('INCONCLUSIVE: MP3 positive control lacks the known input tone.', flush=True)
            return 2
        if not all(offline[k]['tone'] and through_app[k]['tone'] for k in ('aac32','aac64','aac128')):
            print('At least one AAC+ setting failed offline encoding/decoding or integrated delivery; compare stages.', flush=True)
            return 3
        assert all('aac (LC)' in through_app[k]['info'] for k in ('aac32','aac64','aac128')), through_app
        print('Installed app delivered decodable AAC-LC at all three nominal settings.', flush=True)
    return 0

def diagnostic():
    if not (sys.platform == 'win32' and os.environ.get('RUNNER_ENVIRONMENT') == 'github-hosted' and os.environ.get('GITHUB_REF_NAME') == 'ensayo-aac-integrado-495'):
        raise RuntimeError('Run only on the isolated Windows CI branch')
    with tempfile.TemporaryDirectory(prefix='srb495-installed-', ignore_cleanup_errors=True) as tmp:
        root = Path(tmp)
        installer, app = root/'srb-495.exe', root/'app'
        url = 'https://github.com/rubenwilson1/ServiciosRadioBroadcaster-Updates/releases/download/v1.70.495-dev/ServiciosRadioBroadcaster_Setup_DEV.exe'
        with urllib.request.urlopen(url, timeout=75) as stream, installer.open('wb') as out:
            while block := stream.read(1024*1024):
                out.write(block)
        with installer.open('rb') as stream:
            assert hashlib.file_digest(stream, 'sha256').hexdigest() == '7c07cd78a247e0f68e06a0062c48797453332aaa902563dc914dee70fcef7b95'
        subprocess.run([str(installer), '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/NOICONS', '/DIR='+str(app)], check=True, timeout=180)
        build = json.loads((app/'build_info.json').read_text(encoding='utf-8-sig'))
        assert build['version'] == '1.70.495-dev' and build['commit'] == 'b60e482f8d0372483c537a67dfca687cb4ba231e', build
        print('Confirmed exact installed build:', build['version'], build['commit'], flush=True)
        return run(app)

if __name__ == '__main__':
    sys.exit(diagnostic())
