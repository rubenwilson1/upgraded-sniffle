import queue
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
from remote_controller import RemoteAudioController, StreamingResampler
from native_mixer import decode_remote_pcm16le
from remote_pcm import PCM_FORMATS, wire_bitrate
from remote_transport import (BridgeAudioReceiver, DirectAudioReceiver, RemoteFormatError,
                              check_origin_reply, read_packet, request_token, write_packet)
from remote_users import RemoteUsers


class LegacyPcmClient:
    """Test-only listener for older clients still using the PCM sender."""
    def __init__(self, bus):
        self.bus = bus
        self.receivers = {}

    def start_receiver(self, index, host, port, token, *, bitrate, username,
                       on_state, context=None, fingerprint=None, bridge=None):
        source_rate, channels = PCM_FORMATS[bitrate]
        converter = StreamingResampler(source_rate, self.bus.sample_rate)
        def receive(packet):
            pcm = converter.convert(decode_remote_pcm16le(packet, channels))
            self.bus.submit_remote_audio(index, pcm, self.bus.sample_rate, detect=False)
        if bridge is None:
            link = DirectAudioReceiver(host, port, token, receive, context, on_state,
                                       bitrate=bitrate, username=username)
        else:
            link = BridgeAudioReceiver(bridge, token, fingerprint, receive, on_state,
                                       bitrate=bitrate, username=username)
        thread = threading.Thread(target=link.run, daemon=True)
        self.receivers[index] = (link, thread)
        thread.start()

    def stop_receiver(self, index):
        self.receivers.pop(index)[0].stop()

    def close(self):
        for index, (_, thread) in list(self.receivers.items()):
            self.stop_receiver(index)
            thread.join(4)


@unittest.skipUnless(shutil.which('openssl'), 'needs OpenSSL to generate an ephemeral loopback certificate')
class PcmLoopback(unittest.TestCase):
    def test_server_agc_pcm_is_shared_by_direct_and_tunnel(self):
        from agc import AGC_START
        from main_app import BroadcastMasterBus
        from native_cycle import NativeCycleDriver, KIND_MASTER
        from native_engine import NativeEngine
        rate, frames = 48000, 480
        bus = BroadcastMasterBus.__new__(BroadcastMasterBus)
        bus.sample_rate = rate
        bus.vst_enabled = bus.remote_server_use_vst = False
        bus.remote_server_use_procesor = False
        bus.remote_server_use_agc = False
        bus._output_effect_hooks = {}
        bus._agc_engines = {}
        bus._agc_live_settings = dict(AGC_START, enabled=True)
        bus._procesor_engines = {}
        bus._procesor_lock = threading.RLock()
        bus._processor_master_override = True
        bus._procesor_live_settings = {'shape':'Dance','bands':[3,2,1.5,2],'gain':3.,'protect':True}
        with tempfile.TemporaryDirectory() as temp:
            key, crt = Path(temp,'key.pem'), Path(temp,'crt.pem')
            subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1',
                            '-subj','/CN=localhost','-addext','subjectAltName=DNS:localhost,IP:127.0.0.1',
                            '-keyout',str(key),'-out',str(crt)], check=True, capture_output=True)
            srv_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            srv_context.load_cert_chain(str(crt), str(key))
            cli_context = ssl.create_default_context(cafile=str(crt))
            store = RemoteUsers(str(Path(temp,'users.json')))
            store.put('fixture','test-only', maximum=1536000,create=True)
            bus.remote_send_queue = queue.Queue()
            bus.remote_audio = RemoteAudioRouter()
            receive = (queue.Queue(), queue.Queue())
            dst = SimpleNamespace(sample_rate=rate, remote_audio=RemoteAudioRouter(),
                set_remote_receiver=lambda index, value: None,
                submit_remote_audio=lambda i, block, sr, detect: receive[i].put(block.copy()))
            origin, receiver = RemoteAudioController(bus), LegacyPcmClient(dst)
            tx, rx = socket.socketpair()
            conn = {'host':'fixture.invalid','port':8766,'room':'test-room-123456'}
            sockets = {'send': tx, 'receive': rx}
            drv = NativeCycleDriver.open(frames, rate)
            self.assertIsNotNone(drv)
            sid = 'deck_1_Principal'
            drv.add_source(sid, NativeEngine._flags(sid, (), (), None))
            drv.add_dest('master', KIND_MASTER)
            drv.server_config(True, [sid], [])
            dry = np.ascontiguousarray(np.tile([.013, .008], (frames, 1)), dtype=np.float32)
            def cycle():
                drv.submit(sid, dry)
                return drv.run()['server']
            try:
                self.assertIsNone(bus._server_send_effect_hook())  # unmarked routes stay dry
                np.testing.assert_allclose(cycle(), dry)
                bus.remote_server_use_agc = True
                bus.remote_server_use_procesor = True
                stages = []
                apply_agc, apply_procesor = bus._agc_apply, bus._procesor_apply
                def tapped(name, method):
                    def run(k, pcm):
                        out = method(k, pcm)
                        stages[:] = (stages + [(name, pcm.copy(), out.copy())])[-2:]
                        return out
                    return run
                with patch.object(bus, '_agc_apply', tapped('agc',apply_agc)), patch.object(bus,'_procesor_apply',tapped('procesor',apply_procesor)):
                    drv.set_server_hook(bus._server_send_effect_hook())
                    for _ in range(1300):
                        processed = cycle()
                self.assertEqual([s[0] for s in stages], ['agc','procesor'])
                np.testing.assert_array_equal(stages[0][2], stages[1][1])
                self.assertGreater(np.max(np.abs(stages[0][2])), .038)
                self.assertGreater(np.max(np.abs(stages[1][2]-stages[1][1])), .01)
                np.testing.assert_allclose(processed, stages[1][2])
                origin.start_server('127.0.0.1', 0, srv_context, store)
                end = time.monotonic() + 5
                while origin.server.listener is None and time.monotonic() < end:
                    time.sleep(.01)
                port = origin.server.listener.getsockname()[1]
                a, b = threading.Event(), threading.Event()
                pin = hashlib.sha256(ssl.PEM_cert_to_DER_cert(crt.read_text())).hexdigest()
                with patch('remote_bridge_client.connect_bridge', side_effect=lambda *, role, **kw: sockets.pop(role)):
                    origin.start_bridge_sender(conn)
                    receiver.start_receiver(0,'127.0.0.1',port,'test-only',context=cli_context,
                        username='fixture',bitrate=1536000,on_state=lambda state: a.set() if state.startswith('conectada') else None)
                    receiver.start_receiver(1,'',8765,'test-only',fingerprint=pin,bridge=conn,
                        username='fixture',bitrate=1536000,on_state=lambda state: b.set() if state.startswith('conectada') else None)
                    self.assertTrue(a.wait(5) and b.wait(5))
                    for _ in range(10):
                        bus.remote_send_queue.put(processed)
                    actual = [np.concatenate([q.get(timeout=5) for _ in range(5)]) for q in receive]
                    np.testing.assert_allclose(actual[0], actual[1], atol=1e-5)
                    np.testing.assert_allclose(np.mean(actual[0],axis=0), np.mean(processed,axis=0), atol=1e-3)
                    print('Remote server PCM: AGC then Procesor; direct and bridge received identical PCM', flush=True)
            finally:
                receiver.close()
                origin.close()
                drv.close()
                for entry in bus._procesor_engines.values():
                    entry['engine'].close()
                tx.close(); rx.close()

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
            origin, receiver = RemoteAudioController(src), LegacyPcmClient(dst)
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
                        # Paquetes de 5 ms: ~240 muestras por bloque a 48 kHz tras
                        # el remuestreo, nunca un bloque de 20 ms (~960). El primer
                        # bloque puede ser más corto por el arranque del remuestreador.
                        for i, pcm, sr in blocks[1:]:
                            self.assertGreaterEqual(pcm.shape[0], 100)
                            self.assertLessEqual(pcm.shape[0], 300)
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
