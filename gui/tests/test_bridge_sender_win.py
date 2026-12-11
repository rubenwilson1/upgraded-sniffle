"""Exercise the packaged Qt bridge sender with two independent loopback TLS layers."""
import asyncio
import hashlib
import json
from pathlib import Path
import socket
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
        verify_frames(loan)
    finally:
        loan.close()


def verify_frames(conn):
    def exact(count):
        data = b''
        while len(data) < count:
            chunk = conn.recv(count - len(data))
            if not chunk:
                raise EOFError('origin disconnected')
            data += chunk
        return data

    token = json.dumps(dict(user='origin-test', password='origin-loopback-only',
                            bitrate=128000)).encode()
    conn.sendall(len(token).to_bytes(2, 'big') + token)
    assert exact(int.from_bytes(exact(2), 'big')) == b'OK'
    assert exact(int.from_bytes(exact(2), 'big')) == b'\x10\x02\x20\x03'


def receive_direct(port, certificate):
    ctx = ssl.create_default_context(cafile=certificate)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    with socket.create_connection(('127.0.0.1', port), timeout=5) as raw:
        with ctx.wrap_socket(raw, server_hostname='127.0.0.1') as tls:
            verify_frames(tls)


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
            line = await asyncio.wait_for(process.stdout.readline(), 5)
            if not line.strip().isdigit():
                out, err = await process.communicate()
                raise RuntimeError(f'origin did not announce a port: {line!r} {out!r} {err!r}')
            origin_port = int(line)
            communicate = asyncio.create_task(process.communicate())
            receiver_task = None
            try:
                # A finite timeout even if no sender joins the test room.
                async def receiver():
                    stop = threading.Event()
                    try:
                        async with asyncio.timeout(20):
                            await asyncio.to_thread(receive, port, bridge_pin, origin_pin, stop)
                    finally:
                        stop.set()
                async def combined():
                    await asyncio.gather(receiver(), asyncio.to_thread(receive_direct,
                                          origin_port, origin_id['certificate']))
                receiver_task = asyncio.create_task(combined())
                await asyncio.wait((receiver_task, communicate), return_when=asyncio.FIRST_COMPLETED)
                if communicate.done() and process.returncode:
                    out, err = communicate.result()
                    raise RuntimeError(f'native sender exited {process.returncode}: {out!r} {err!r}; bridge pending={len(relay.pending)} paired={len(relay.active)}')
                await receiver_task
                print('Bridge and direct origin: received authenticated frames; waiting for shutdown', flush=True)
                out, err = await asyncio.wait_for(asyncio.shield(communicate), 25)
                if process.returncode:
                    raise RuntimeError(f'native sender exited {process.returncode}: {out!r} {err!r}')
                print('Double TLS loopback: bridge pin, origin pin, origin auth and binary audio frame OK')
                print('Direct origin TLS loopback: certificate, auth, binary frame and shutdown OK')
            except Exception:
                print(f'Bridge diagnostic: pending={len(relay.pending)} paired={len(relay.active)} forwarded={relay.total_bytes}')
                if process.returncode is None:
                    process.kill()
                out, err = await communicate
                print(f'Native sender diagnostic: exit={process.returncode}, stdout={out!r}, stderr={err!r}')
                raise
            finally:
                if receiver_task is not None and not receiver_task.done():
                    receiver_task.cancel()
                    await asyncio.gather(receiver_task, return_exceptions=True)
                if process.returncode is None:
                    process.kill()
                    await communicate



if __name__ == '__main__':
    asyncio.run(run(Path(sys.argv[1]).resolve()))
