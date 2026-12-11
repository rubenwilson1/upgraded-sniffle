"""Exercise the packaged Qt bridge sender with two independent loopback TLS layers."""
import asyncio
import hashlib
import json
from pathlib import Path
import ssl
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from remote_bridge import Bridge
from remote_bridge_client import connect_bridge, InnerTLS
from remote_identity import ensure_identity
import threading


def receive(port, bridge_pin, origin_pin, stop):
    tunnel = connect_bridge('127.0.0.1', port, fingerprint=bridge_pin,
                            room='room_loopback_test_2026', role='receive',
                            username='bridge-test', password='bridge-loopback-only', stop_event=stop)
    loan = InnerTLS(tunnel, None, fingerprint=origin_pin)
    try:
        def exact(count):
            data = b''
            while len(data) < count:
                chunk = loan.recv(count - len(data))
                if not chunk:
                    raise EOFError('origin disconnected')
                data += chunk
            return data

        token = json.dumps(dict(user='origin-test', password='origin-loopback-only',
                                bitrate=128000)).encode()
        loan.sendall(len(token).to_bytes(2, 'big') + token)
        assert exact(int.from_bytes(exact(2), 'big')) == b'OK'
        assert exact(int.from_bytes(exact(2), 'big')) == b'\x10\x02\x20\x03'
    finally:
        loan.close()


def pin(path):
    return hashlib.sha256(ssl.PEM_cert_to_DER_cert(Path(path).read_text())).hexdigest()


async def run(exe):
    with tempfile.TemporaryDirectory(prefix='srb-loopback-') as tmp:
        bridge_id = ensure_identity(Path(tmp) / 'bridge', hostname='127.0.0.1')
        origin_id = ensure_identity(Path(tmp) / 'origin', hostname='127.0.0.1')
        bridge_pin = pin(bridge_id['certificate'])
        origin_pin = pin(origin_id['certificate'])
        assert bridge_pin != origin_pin
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.load_cert_chain(bridge_id['certificate'], bridge_id['private_key'])
        relay = Bridge(None, authorize_user=lambda u, p: (u, p) == ('bridge-test', 'bridge-loopback-only'))
        async with await asyncio.start_server(relay.handle, host='127.0.0.1', port=0, ssl=ctx) as listener:
            port = listener.sockets[0].getsockname()[1]
            process = await asyncio.create_subprocess_exec(str(exe), origin_id['certificate'],
                        origin_id['private_key'], str(port), bridge_pin,
                        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            try:
                # A finite timeout even if no sender joins the test room.
                async def receiver():
                    stop = threading.Event()
                    try:
                        async with asyncio.timeout(20):
                            await asyncio.to_thread(receive, port, bridge_pin, origin_pin, stop)
                    finally:
                        stop.set()
                await receiver()
                out, err = await asyncio.wait_for(process.communicate(), 10)
                if process.returncode:
                    raise RuntimeError(f'native sender exited {process.returncode}: {out!r} {err!r}')
                print('Double TLS loopback: bridge pin, origin pin, origin auth and binary audio frame OK')
            finally:
                if process.returncode is None:
                    process.kill()
                    await process.wait()


if __name__ == '__main__':
    asyncio.run(run(Path(sys.argv[1]).resolve()))
