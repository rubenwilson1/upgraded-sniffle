"""Off-air HTTP-01 issue/renew against a loopback Pebble CA; never contact a public CA."""
import argparse
import json
import os
from pathlib import Path
import socket
import socketserver
import ssl
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

from cryptography import x509

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from acme_lego import lego_command, lego_major

HOST = 'stream.example.test'
EMAIL = 'radio@example.test'


def dns_response(data):
    if len(data) < 17 or data[4:6] != b'\x00\x01':
        return b''
    i = 12
    labels = []
    while i < len(data) and 0 < data[i] <= 63:
        count = data[i]
        labels.append(data[i+1:i+count+1])
        i += count+1
    if i + 5 > len(data) or data[i] != 0:
        return b''
    domain = b'.'.join(labels).decode('ascii').lower()
    qtype, qclass = struct.unpack_from('!HH', data, i+1)
    address = b'\x7f\x00\x00\x01'
    answer = b'\xc0\x0c' + struct.pack('!HHIH', 1, 1, 5, 4) + address if domain == HOST and qtype == qclass == 1 else b''
    return data[:2] + struct.pack('!HHHHH', 0x8180, 1, bool(answer), 0, 0) + data[12:i+5] + answer


class LocalDNS(socketserver.StreamRequestHandler):
    def handle(self):
        size = self.rfile.read(2)
        if len(size) == 2:
            payload = dns_response(self.rfile.read(int.from_bytes(size, 'big')))
            if payload:
                self.wfile.write(len(payload).to_bytes(2, 'big') + payload)


def port():
    with socket.socket() as server:
        server.bind(('127.0.0.1', 0))
        return server.getsockname()[1]


def test_tls(cert, key, root_ca):
    ca = ssl.create_default_context(cadata=root_ca)
    server_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_ctx.load_cert_chain(cert, key)
    with socket.socket() as server:
        server.bind(('127.0.0.1', 0))
        server.settimeout(8)
        server.listen()
        def serve():
            conn, _ = server.accept()
            with server_ctx.wrap_socket(conn, server_side=True) as secure:
                secure.sendall(b'pebble')
        worker = threading.Thread(target=serve, daemon=True)
        worker.start()
        with ca.wrap_socket(socket.create_connection(server.getsockname(), timeout=8), server_hostname=HOST) as conn:
            assert conn.recv(32) == b'pebble'
        worker.join(timeout=8)
        assert not worker.is_alive()


def check_lego(executable, folder, authority_env, challenge, root_ca):
    major = lego_major(executable)
    serials = []
    for renewal in (False, True):
        args = lego_command(executable, folder, EMAIL, HOST)
        listen = '127.0.0.1:' + str(challenge)
        if major == 4:
            phase = args.index('renew') if 'renew' in args else len(args)-1
            args[phase:phase] = ['--http.port', listen]
        else:
            args += ['--http.address', listen]
        if renewal:
            args += ['--no-random-sleep', '--ari-disable']  # deterministic sandbox only
        completed = subprocess.run(args, timeout=40, env=authority_env, capture_output=True, text=True)
        if completed.returncode:
            raise RuntimeError((completed.stdout+completed.stderr)[-3000:])
        cert = folder / 'certificates' / (HOST + '.crt')
        key = cert.with_suffix('.key')
        leaf = x509.load_pem_x509_certificate(cert.read_bytes())
        test_tls(cert, key, root_ca)
        serials.append(leaf.serial_number)
    assert serials[0] != serials[1], (major, 'renewal did not replace the leaf')
    print(f'PASS Lego {major}: HTTP-01, emisión, renovación y ambos HTTPS por cadena y nombre', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pebble', required=True, type=Path)
    parser.add_argument('lego', nargs='+', type=Path)
    opts = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='srb-lego-test-') as tmp, socketserver.ThreadingTCPServer(('127.0.0.1', 0), LocalDNS) as dns:
        folder = Path(tmp)
        threading.Thread(target=dns.serve_forever, daemon=True).start()
        plane, management, challenge = port(), port(), port()
        assert len({plane, management, challenge}) == 3
        control_cert, control_key = folder/'local-control.crt', folder/'local-control.key'
        subprocess.run(['openssl','req','-x509','-nodes','-newkey','ec','-pkeyopt','ec_paramgen_curve:P-256',
                        '-keyout',str(control_key),'-out',str(control_cert),'-days','1','-subj','/CN=localhost',
                        '-addext','subjectAltName=IP:127.0.0.1'], check=True, capture_output=True)
        control_key.chmod(0o600)
        config = {'pebble': {'listenAddress':f'127.0.0.1:{plane}', 'managementListenAddress':f'127.0.0.1:{management}',
                            'certificate':str(control_cert), 'privateKey':str(control_key), 'httpPort':challenge,
                            'tlsPort':port(), 'keyAlgorithm':'ecdsa',
                            'profiles':{'default':{'description':'test', 'validityPeriod':86400}}}}
        config_file = folder/'pebble.json'
        config_file.write_text(json.dumps(config), encoding='utf-8')
        pebble_env = {name: val for name, val in os.environ.items() if 'PROXY' not in name.upper()}
        pebble_env.update(PEBBLE_VA_NOSLEEP='1', PEBBLE_WFE_NONCEREJECT='0')
        pebble_env.pop('PEBBLE_VA_ALWAYS_VALID', None)
        with (folder/'pebble.log').open('w+') as log:
            pebble = subprocess.Popen([str(opts.pebble.resolve()), '-config', str(config_file), '-dnsserver',
                                      f'127.0.0.1:{dns.server_address[1]}'], env=pebble_env, stdout=log, stderr=log)
            try:
                ctx = ssl.create_default_context(cafile=str(control_cert))
                no_proxy = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=ctx))
                deadline = time.monotonic()+12
                while True:
                    try:
                        with no_proxy.open(f'https://127.0.0.1:{management}/roots/0', timeout=2) as response:
                            trust = response.read().decode('ascii')
                        break
                    except (urllib.error.URLError, TimeoutError):
                        if pebble.poll() is not None or time.monotonic()>deadline:
                            raise
                        time.sleep(.1)
                env = {name: val for name, val in os.environ.items() if not name.startswith('LEGO_')}
                env.update(LEGO_SERVER=f'https://127.0.0.1:{plane}/dir', LEGO_CA_CERTIFICATES=str(control_cert),
                           NO_PROXY='127.0.0.1', no_proxy='127.0.0.1')
                for index, lego in enumerate(opts.lego):
                    check_lego(lego.resolve(), folder/f'lego-{index}', env, challenge, trust)
            except Exception:
                log.seek(0)
                print(log.read()[-2500:], file=sys.stderr)
                raise
            finally:
                pebble.terminate()
                pebble.wait(timeout=6)
                dns.shutdown()


if __name__ == '__main__':
    main()
