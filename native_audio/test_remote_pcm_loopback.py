import queue
import json
import logging
import hashlib
from unittest.mock import patch
from pathlib import Path
import shutil
import socket
import ssl
import subprocess
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest

import numpy as np
from remote_audio import RemoteAudioRouter
from remote_controller import RemoteAudioController
from remote_pcm import PCM_FORMATS, wire_bitrate
from remote_transport import check_origin_reply, RemoteFormatError, request_token, read_packet, write_packet
from remote_users import RemoteUsers


@unittest.skipUnless(shutil.which('openssl'), 'needs OpenSSL to generate an ephemeral loopback certificate')
class PcmLoopback(unittest.TestCase):
    def test_matched_origin_receiver_all_18_modes_and_legacy_rejection(self):
        logger = logging.getLogger('remote_transport')
        previous_level = logger.level
        self.addCleanup(logger.setLevel, previous_level)
        logger.setLevel(logging.CRITICAL)
        with tempfile.TemporaryDirectory() as temp:
            key, crt = Path(temp,'key.pem'), Path(temp,'crt.pem')
            subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes', '-days','1',
                            '-subj','/CN=localhost','-addext','subjectAltName=DNS:localhost,IP:127.0.0.1',
                            '-keyout',str(key),'-out',str(crt)], check=True, capture_output=True)
            srv_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            srv_context.load_cert_chain(str(crt), str(key))
            cli_context = ssl.create_default_context(cafile=str(crt))
            store = RemoteUsers(str(Path(temp,'users.json')))
            store.put('fixture','test-only', maximum=1536000,create=True)
            store.put('limited','test-only', maximum=256000,create=True)
            src = SimpleNamespace(sample_rate=48000, remote_send_queue=queue.Queue(), remote_audio=RemoteAudioRouter())
            received = queue.Queue()
            dst = SimpleNamespace(sample_rate=48000, remote_audio=RemoteAudioRouter(),
                set_remote_receiver=lambda index, value: None,
                submit_remote_audio=lambda i, block, sr, detect: received.put((i,block.copy(),sr)))
            origin, receiver = RemoteAudioController(src), RemoteAudioController(dst)
            try:
                origin.start_server('127.0.0.1', 0, srv_context, store)
                deadline = time.monotonic() + 5
                while origin.server.listener is None and time.monotonic() < deadline:
                    time.sleep(.01)
                port = origin.server.listener.getsockname()[1]
                for code, (rate, channels) in PCM_FORMATS.items():
                    with self.subTest(rate=rate, channels=channels):
                        connected = threading.Event()
                        receiver.start_receiver(0,'127.0.0.1',port,'test-only',context=cli_context,
                            username='fixture',bitrate=code,
                            on_state=lambda state: connected.set() if state=='conectada' else None)
                        self.assertTrue(connected.wait(4))
                        # Descartar bloques aún en tránsito del modo anterior.
                        while not received.empty(): received.get_nowait()
                        block = np.tile([.5, .25], (960,1)).astype(np.float32)
                        for _ in range(8): src.remote_send_queue.put(block)
                        blocks = [received.get(timeout=5)]
                        deadline = time.monotonic() + 1.5
                        while len(blocks) < 8 and time.monotonic() < deadline:
                            try: blocks.append(received.get(timeout=.2))
                            except queue.Empty: break
                        self.assertGreaterEqual(len(blocks), 4)
                        for i, pcm, sr in blocks:
                            self.assertEqual((i,sr,pcm.shape[1]), (0,48000,2))
                        # Paquetes nuevos de 25 ms: ~1200 muestras por bloque a 48 kHz
                        # tras el remuestreo. El primer bloque puede ser más corto.
                        for i, pcm, sr in blocks[1:]:
                            self.assertGreaterEqual(pcm.shape[0], 1000)
                            self.assertLessEqual(pcm.shape[0], 1300)
                        pcm = blocks[-1][1]
                        self.assertGreater(np.max(np.abs(pcm)), .15)
                        self.assertEqual(wire_bitrate(code), rate*channels*16)
                        if channels == 1:
                            np.testing.assert_allclose(pcm[:,0],pcm[:,1],atol=.001)
                        else:
                            self.assertGreater(np.max(pcm[:,0]-pcm[:,1]), .1)
                        link, worker = receiver.receivers[0]
                        receiver.stop_receiver(0)
                        worker.join(4)
                        self.assertFalse(worker.is_alive())
                        deadline = time.monotonic() + 1.2
                        while origin.server.active_bitrates() and time.monotonic() < deadline:
                            src.remote_send_queue.put(block)
                            time.sleep(.01)
                        self.assertFalse(origin.server.active_bitrates())
                        deadline = time.monotonic() + .2
                        while not src.remote_send_queue.empty() and time.monotonic() < deadline:
                            time.sleep(.005)
                        while not received.empty(): received.get_nowait()
                for user, code, expected in (('fixture',128000,b'FORMAT_PCM_REQUIRED'),
                                              ('limited',1536000,b'ERR')):
                    with cli_context.wrap_socket(socket.create_connection(('127.0.0.1',port),timeout=3),
                                                 server_hostname='localhost') as client:
                        write_packet(client,request_token('test-only',code,user))
                        self.assertEqual(read_packet(client),expected)
                with self.assertRaisesRegex(RemoteFormatError,'no aceptó PCM'):
                    check_origin_reply(b'OK')

                with self.assertRaisesRegex(ValueError,'no se convierten'):
                    receiver.start_receiver(0,'127.0.0.1',port,'test-only',username='fixture',bitrate=128000)
                self.assertEqual(store.read()['limited']['maximum'],256000)
                # Opaque bridge transport is modelled by a socket pair; both
                # real bridge roles and inner TLS handshake remain in use.
                wrapped = ssl.PEM_cert_to_DER_cert(crt.read_text())
                pin = hashlib.sha256(wrapped).hexdigest()
                tx, rx = socket.socketpair()
                sockets = {'send': tx, 'receive': rx}
                try:
                    for endpoint in sockets.values(): endpoint.settimeout(4)
                    with patch('remote_bridge_client.connect_bridge', side_effect=lambda *, role, **kw: sockets.pop(role)):
                        origin.start_bridge_sender({'host':'fixture.invalid','port':8766,'room':'test-room-123456'})
                        connected = threading.Event()
                        receiver.start_receiver(0,'',8765,'test-only',fingerprint=pin,
                            username='fixture',bitrate=1536000,
                            bridge={'host':'fixture.invalid','port':8766,'room':'test-room-123456'},
                            on_state=lambda state: connected.set() if state.startswith('conectada') else None)
                        self.assertTrue(connected.wait(5))
                        for _ in range(8): src.remote_send_queue.put(block)
                        _, pcm, sr = received.get(timeout=5)
                        self.assertEqual(sr, 48000)
                        self.assertGreater(np.max(pcm[:,0]-pcm[:,1]), .1)
                        link, worker = receiver.receivers[0]
                        receiver.stop_receiver(0)
                        worker.join(4)
                        self.assertFalse(worker.is_alive())
                        origin.stop_bridge_sender(('fixture.invalid',8766,'test-room-123456'))
                finally:
                    tx.close()
                    rx.close()
            finally:
                receiver.close()
                origin.close()

    def test_new_receiver_accepts_an_old_servers_5ms_packets(self):
        with tempfile.TemporaryDirectory() as temp:
            key, crt = Path(temp, 'key.pem'), Path(temp, 'crt.pem')
            subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1',
                            '-subj', '/CN=localhost', '-addext', 'subjectAltName=DNS:localhost,IP:127.0.0.1',
                            '-keyout', str(key), '-out', str(crt)], check=True, capture_output=True)
            server_tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            server_tls.load_cert_chain(str(crt), str(key))
            client_tls = ssl.create_default_context(cafile=str(crt))
            received, registration = queue.Queue(), queue.Queue()
            stop = threading.Event()
            dst = SimpleNamespace(sample_rate=48000, remote_audio=RemoteAudioRouter(),
                set_remote_receiver=lambda i, enable: None,
                submit_remote_audio=lambda i, pcm, sr, detect: received.put((i, pcm.copy(), sr)))
            receiver = RemoteAudioController(dst)
            with socket.socket() as listener:
                listener.bind(('127.0.0.1', 0))
                listener.listen()
                listener.settimeout(5)
                port = listener.getsockname()[1]

                def old_origin():
                    try:
                        conn, _ = listener.accept()
                        with conn, server_tls.wrap_socket(conn, server_side=True) as client:
                            client.settimeout(5)
                            token = json.loads(read_packet(client))
                            # 454 reads only these fields and optionally srb_clock_v1.
                            registration.put((token.get('user'), token.get('bitrate')))
                            write_packet(client, b'OK_PCM16')
                            pcm = np.tile([16384, 8192], (240, 1)).astype('<i2').tobytes()
                            for _ in range(8):
                                write_packet(client, pcm)
                            stop.wait(5)
                    except Exception as exc:
                        registration.put(exc)

                worker = threading.Thread(target=old_origin, daemon=True)
                worker.start()
                try:
                    receiver.start_receiver(0, '127.0.0.1', port, 'test-only', context=client_tls,
                        username='fixture', bitrate=1536000)
                    self.assertEqual(registration.get(timeout=5), ('fixture', 1536000))
                    for _ in range(3):
                        index, pcm, rate = received.get(timeout=5)
                        self.assertEqual((index, pcm.shape, rate), (0, (240, 2), 48000))
                        np.testing.assert_allclose(pcm.max(axis=0), [.5, .25])
                finally:
                    stop.set()
                    receiver.close()
                    worker.join(6)
                self.assertFalse(worker.is_alive())
                self.assertTrue(registration.empty())

    def test_new_server_keeps_5ms_packets_for_an_old_client(self):
        with tempfile.TemporaryDirectory() as temp:
            key, crt = Path(temp,'key.pem'), Path(temp,'crt.pem')
            subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes', '-days','1',
                            '-subj','/CN=localhost','-addext','subjectAltName=DNS:localhost,IP:127.0.0.1',
                            '-keyout',str(key),'-out',str(crt)], check=True, capture_output=True)
            srv_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            srv_context.load_cert_chain(str(crt), str(key))
            cli_context = ssl.create_default_context(cafile=str(crt))
            store = RemoteUsers(str(Path(temp,'users.json')))
            store.put('fixture','test-only', maximum=1536000,create=True)
            src = SimpleNamespace(sample_rate=48000, remote_send_queue=queue.Queue(), remote_audio=RemoteAudioRouter())
            received = queue.Queue()
            dst = SimpleNamespace(sample_rate=48000, remote_audio=RemoteAudioRouter(),
                set_remote_receiver=lambda index, value: None,
                submit_remote_audio=lambda i, block, sr, detect: received.put((i,block.copy(),sr)))
            origin, receiver = RemoteAudioController(src), RemoteAudioController(dst)
            try:
                origin.start_server('127.0.0.1', 0, srv_context, store)
                deadline = time.monotonic() + 5
                while origin.server.listener is None and time.monotonic() < deadline:
                    time.sleep(.01)
                port = origin.server.listener.getsockname()[1]
                old_token = {'user': 'fixture', 'password': 'test-only', 'bitrate': 1536000}
                with cli_context.wrap_socket(socket.create_connection(('127.0.0.1',port),timeout=3),
                                             server_hostname='localhost') as client:
                    write_packet(client, json.dumps(old_token).encode())
                    self.assertEqual(read_packet(client), b'OK_PCM16')
                    connected = threading.Event()
                    receiver.start_receiver(0,'127.0.0.1',port,'test-only',context=cli_context,
                        username='fixture',bitrate=1536000,
                        on_state=lambda state: connected.set() if state=='conectada' else None)
                    self.assertTrue(connected.wait(4))
                    block = np.tile([.5, .25], (960,1)).astype(np.float32)
                    for _ in range(8): src.remote_send_queue.put(block)
                    packet = read_packet(client)
                    self.assertEqual(len(packet), 240 * 2 * 2)  # cliente antiguo: 5 ms a 48 kHz estéreo
                    _, pcm, sr = received.get(timeout=5)
                    self.assertEqual(sr, 48000)
                    self.assertGreaterEqual(pcm.shape[0], 1000)  # cliente nuevo: 25 ms
                    self.assertLessEqual(pcm.shape[0], 1300)
                    link, worker = receiver.receivers[0]
                    receiver.stop_receiver(0)
                    worker.join(4)
            finally:
                receiver.close()
                origin.close()
