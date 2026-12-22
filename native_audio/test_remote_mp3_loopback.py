import hashlib
import logging
from pathlib import Path
import queue
import shutil
import socket
import ssl
import subprocess
import tempfile
import threading
import time
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

import numpy as np
from dtmf_detector import DTMFDetector
from mf_detector import LowMFSequenceDetector
from remote_audio import RemoteAudioRouter
from remote_controller import RemoteAudioController
from remote_mp3 import MP3_FORMATS, RemoteMP3Decoder, RemoteMP3Encoder
from remote_pcm import PCM_FORMATS, wire_bitrate
from remote_transport import (MP3_ORIGIN_OK, PCM_ORIGIN_OK, check_origin_reply,
                              read_packet, request_token, write_packet, RemoteFormatError)
from remote_users import RemoteUsers


class CodecTests(unittest.TestCase):
    def test_all_advertised_wire_profiles_and_packet_independence(self):
        self.assertTrue(set(MP3_FORMATS).isdisjoint(PCM_FORMATS))
        for code, (rate, channels, bitrate) in MP3_FORMATS.items():
            with self.subTest(rate=rate, channels=channels, bitrate=bitrate):
                enc=RemoteMP3Encoder(code); n=enc.frame_size
                block=np.tile([.3,.18],(n,1)).astype(np.float32)
                packets=[p for _ in range(18) for p in enc.encode(block)]
                self.assertGreater(len(packets),10)
                self.assertAlmostEqual(sum(map(len,packets))*8*rate/len(packets)/n,bitrate,delta=250)
                self.assertEqual(wire_bitrate(code),bitrate)
                dec=RemoteMP3Decoder(code)
                for p in packets[4::3]:
                    self.assertEqual(dec.decode(p)[0].shape,(n,2))

    def test_reliable_disconnection_tones_and_no_plain_programme_trigger(self):
        for code in (2000081,2000082,2001282,2003202,2100321,2100322,2100641,2101282):
            enc=RemoteMP3Encoder(code); rate,_,_=MP3_FORMATS[code]; n=enc.frame_size
            dec=RemoteMP3Decoder(code); mf=LowMFSequenceDetector([11],3,5,rate,-50)
            dtmf=DTMFDetector('45',rate,duration_ms=80)
            matches=[]
            for i in range(round(7.5*rate/n)):
                t=(np.arange(n)+i*n)/rate
                phase=(t>=1.3)&(t<4.7); four=(t>=5.05)&(t<5.38); five=(t>=5.60)&(t<5.93)
                x=(.02*np.sin(2*np.pi*229*t)+.03*np.sin(2*np.pi*671*t)+.34*phase*np.sin(2*np.pi*11*t)+
                   .22*four*(np.sin(2*np.pi*770*t)+np.sin(2*np.pi*1209*t))+
                   .22*five*(np.sin(2*np.pi*770*t)+np.sin(2*np.pi*1336*t)))
                pcm=np.tile(x[:,None],(1,2)).astype(np.float32)
                for packet in enc.encode(pcm):
                    for block in dec.decode(packet):
                        if mf.process_chunk(block):matches.append(('MF',t[-1]))
                        if dtmf.process_chunk(block):matches.append(('DTMF',t[-1]))
            self.assertEqual([name for name,_ in matches],['MF','DTMF'],(code,matches))
            self.assertTrue(3.7 < matches[0][1] < 4.8,(code,matches))
            self.assertTrue(5.6 < matches[1][1] < 6.25,(code,matches))


@unittest.skipUnless(shutil.which('openssl'),'ephemeral loopback cert required')
class EndpointTests(unittest.TestCase):
    def test_direct_and_opaque_bridge_mp3_keep_legacy_server_pcm(self):
        with tempfile.TemporaryDirectory() as root:
            key,cert=Path(root,'key.pem'),Path(root,'cert.pem')
            subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1',
                            '-subj','/CN=localhost','-addext','subjectAltName=DNS:localhost,IP:127.0.0.1',
                            '-keyout',str(key),'-out',str(cert)],check=True,capture_output=True)
            sc=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);sc.load_cert_chain(cert,key)
            cc=ssl.create_default_context(cafile=str(cert)); store=RemoteUsers(str(Path(root,'test_users.json')))
            store.put('fixture','disposable',maximum=1536000,create=True)
            src=NS(sample_rate=48000,remote_send_queue=queue.Queue(),remote_audio=RemoteAudioRouter())
            received=queue.Queue()
            dst=NS(sample_rate=48000,remote_audio=RemoteAudioRouter(),set_remote_receiver=lambda *a:None,
                   submit_remote_audio=lambda i,b,sr,detect:received.put((i,b.copy(),sr)))
            server,client=RemoteAudioController(src),RemoteAudioController(dst)
            try:
                server.start_server('127.0.0.1',0,sc,store)
                deadline=time.monotonic()+3
                while server.server.listener is None and time.monotonic()<deadline:time.sleep(.01)
                port=server.server.listener.getsockname()[1]; code=2101282
                connected=[threading.Event() for _ in range(4)]
                def watch(i):return lambda s: connected[i].set() if s.startswith('conectada') else None
                for bitrate, message in ((1536000, 'PCM ya no se admite'), (128000, 'Opus no se convierten'), (2001282, 'Recepción MP3 anterior')):
                    with self.assertRaisesRegex(ValueError, message):
                        client.start_receiver(0,'127.0.0.1',port,'disposable',context=cc,username='fixture',bitrate=bitrate)
                self.assertFalse(client.receivers)
                client.start_receiver(1,'127.0.0.1',port,'disposable',context=cc,username='fixture',bitrate=code,on_state=watch(1))
                self.assertTrue(connected[1].wait(4))
                self.assertEqual(server.server.active_bitrates(),{code})
                def send():
                    q=np.arange(960)/48000
                    for _ in range(22):
                        src.remote_send_queue.put(np.stack((.35*np.sin(2*np.pi*500*q),.17*np.sin(2*np.pi*800*q)),axis=1).astype(np.float32))
                        time.sleep(.008)
                send(); audio={1:[]}
                while any(len(v)<4 for v in audio.values()):
                    i,b,sr=received.get(timeout=4);self.assertEqual(sr,48000);audio[i].append(b)
                self.assertTrue(1200 < audio[1][0].shape[0] < 1260)
                self.assertEqual(audio[1][0].shape[1], 2)
                self.assertGreater(np.max(np.abs(np.concatenate(audio[1]))),.15)
                with cc.wrap_socket(socket.create_connection(('127.0.0.1',port),timeout=3),server_hostname='localhost') as legacy:
                    write_packet(legacy,b'{"user":"fixture","password":"disposable","bitrate":1536000}');self.assertEqual(read_packet(legacy),PCM_ORIGIN_OK)
                with self.assertRaisesRegex(RemoteFormatError, 'Comprueba que admita MP3'):
                    check_origin_reply(b'FORMAT_PCM_REQUIRED',MP3_ORIGIN_OK)
                pin=hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.read_text())).hexdigest(); a,b=socket.socketpair()
                endpoints={'send':a,'receive':b}; bridge=dict(host='fixture.invalid',port=8766,room='test-room-123456')
                try:
                    with patch('remote_bridge_client.connect_bridge',side_effect=lambda *,role,**kw: endpoints.pop(role)):
                        server.start_bridge_sender(bridge)
                        client.start_receiver(2,'',8765,'disposable',fingerprint=pin,username='fixture',bitrate=code,bridge=bridge,on_state=watch(2))
                        self.assertTrue(connected[2].wait(4));send()
                        while True:
                            i,decoded,sr=received.get(timeout=4)
                            if i==2 and np.max(np.abs(decoded))>.15:break
                        self.assertGreater(decoded.shape[0], 1200)
                        self.assertEqual(decoded.shape[1],2)
                        client.stop_receiver(2);server.stop_bridge_sender(('fixture.invalid',8766,'test-room-123456'))
                finally:a.close();b.close()
                a,b=socket.socketpair()
                endpoints={'send':a,'receive':b}
                try:
                    with socket.socket() as unavailable, patch('remote_bridge_client.connect_bridge',side_effect=lambda *,role,**kw: endpoints.pop(role)):
                        # Bound but not listening: direct fails without reaching another host.
                        unavailable.bind(('127.0.0.1',0))
                        server.start_bridge_sender(bridge)
                        client.start_receiver(3,'127.0.0.1',unavailable.getsockname()[1],'disposable',
                            context=cc,fingerprint=pin,username='fixture',bitrate=code,bridge=bridge,
                            automatic=True,on_state=watch(3))
                        self.assertTrue(connected[3].wait(4));send()
                        deadline=time.monotonic()+4
                        while time.monotonic()<deadline:
                            i,decoded,sr=received.get(timeout=max(.01,deadline-time.monotonic()))
                            if i==3 and np.max(np.abs(decoded))>.15:break
                        else:self.fail('No MP3 audio from automatic bridge fallback')
                        self.assertGreater(decoded.shape[0], 1200)
                        self.assertEqual(decoded.shape[1],2)
                        client.stop_receiver(3);server.stop_bridge_sender(('fixture.invalid',8766,'test-room-123456'))
                finally:a.close();b.close()
            finally:client.close();server.close()
