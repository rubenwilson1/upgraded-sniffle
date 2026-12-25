"""Loopback-only acceptance of a SHOUTcast v1 listener response."""
import http.client
import io
import logging
import os
from pathlib import Path
import socketserver
import ssl
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch

import numpy as np

from icy_relay import LegacyIcyFeed, legacy_source
from remote_identity import ensure_identity
from stream_manager import PersistentURLStreamManager


class StreamServer(socketserver.ThreadingTCPServer):
    daemon_threads = True

    def get_request(self):
        sock, addr = super().get_request()
        sock.settimeout(5)
        if self.tls:
            try:
                sock = self.tls.wrap_socket(sock, server_side=True)
            except OSError:
                sock.close()
                raise
        return sock, addr


class StreamHandler(socketserver.StreamRequestHandler):
    def handle(self):
        try:
            request = [self.rfile.readline(4096)]
            while len(request) < 40:
                line = self.rfile.readline(4096)
                if line in (b"\r\n", b""):
                    break
                request.append(line)
            self.server.requests.append(request)
            self.wfile.write(self.server.head)
            if self.server.continuous:
                while not self.server.done.is_set():
                    self.wfile.write(self.server.body)
                    self.server.done.wait(.015)
            else:
                self.wfile.write(self.server.body)
        except OSError:
            pass


class CapturedBus:
    def __init__(self):
        self.pcm = []
        self.audible = threading.Event()

    def clear_source(self, name):
        pass

    def submit_audio(self, name, audio, rate):
        if name == "relay" and rate == 44100:
            self.pcm.append(np.asarray(audio).copy())
            if len(self.pcm) >= 10:
                self.audible.set()


class IcyRelayTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ffmpeg = os.environ.get("SRB_TEST_FFMPEG", "ffmpeg")
        cls.audio = subprocess.check_output([
            cls.ffmpeg, "-nostdin", "-v", "error", "-f", "lavfi", "-i",
            "sine=frequency=780:sample_rate=44100", "-t", "1.5", "-ac", "2",
            "-c:a", "libmp3lame", "-b:a", "96k", "-f", "mp3", "pipe:1"
        ], timeout=15)

    def setUp(self):
        env = patch.dict(os.environ, {k: "" for k in (
            "http_proxy", "HTTP_PROXY", "https_proxy", "HTTPS_PROXY", "all_proxy", "ALL_PROXY")})
        env.start()
        self.addCleanup(env.stop)

    def server(self, status, content_type=b"audio/mpeg", *, metaint="none", body=None, tls=None, continuous=False):
        srv = StreamServer(("127.0.0.1", 0), StreamHandler)
        srv.tls = tls
        srv.done = threading.Event()
        srv.requests = []
        srv.head = status + b"\r\nContent-Type: " + content_type + b"\r\nConnection: close\r\n"
        if metaint != "none":
            srv.head += b"icy-name:MixFM\r\nicy-metaint: " + str(metaint).encode() + b"\r\n"
        srv.head += b"\r\n"
        srv.body = self.audio if body is None else body
        srv.continuous = continuous
        th = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": .05}, daemon=True)
        th.start()
        def stop():
            srv.done.set()
            srv.shutdown()
            srv.server_close()
            th.join(1)
        self.addCleanup(stop)
        return srv, f"{'https' if tls else 'http'}://127.0.0.1:{srv.server_address[1]}/;"

    def play(self, url):
        bus = CapturedBus()
        states = []
        def changed(state):
            states.append(state)
            if state == "live":
                relay.ready.set()
        relay = PersistentURLStreamManager(bus, changed)
        with patch("stream_manager.find_ffmpeg", return_value=self.ffmpeg):
            try:
                self.assertTrue(relay.start_stream(url, -2))
                self.assertTrue(bus.audible.wait(12), f"states={states}")
            finally:
                relay.shutdown()
        self.assertFalse(relay.thread.is_alive())
        self.assertIn("live", states)
        pcm = np.concatenate(bus.pcm)
        self.assertTrue(np.isfinite(pcm).all())
        self.assertGreater(float(np.sqrt(np.mean(pcm ** 2))), .01)
        self.assertEqual(pcm.shape[1], 2)
        return relay.stream_title

    def test_normal_http_and_https_use_ffmpeg_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            ident = ensure_identity(Path(tmp) / "loopback", hostname="127.0.0.1")
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(ident["certificate"], ident["private_key"])
            for tls in (None, context):
                with self.subTest(https=bool(tls)):
                    srv, url = self.server(b"HTTP/1.1 200 OK", tls=tls, continuous=True)
                    self.play(url)
                    self.assertEqual(len(srv.requests), 1)
                    self.assertFalse(any(b"ServiciosRadioBroadcaster" in x for x in srv.requests[0]))

    def test_legacy_feed_strips_only_metadata_and_preserves_every_mp3_byte(self):
        interval = 1024
        title = b"StreamTitle='MixFM - Loopback';"
        self.assertLessEqual(len(title), 32)
        meta = b"\x02" + title.ljust(32, b"\x00")
        pieces = [self.audio[i:i + interval] for i in range(0, len(self.audio), interval)]
        wire = b"".join(chunk + (meta if i == 0 else b"\0") if len(chunk) == interval else chunk
                        for i, chunk in enumerate(pieces))
        srv, url = self.server(b"ICY 200 OK", metaint=interval, body=wire)
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "received.mp3"
            titles = []
            LegacyIcyFeed(legacy_source(url)).pump(dest.open("wb"), titles.append)
            self.assertEqual(dest.read_bytes(), self.audio)
        self.assertEqual(titles, ["MixFM - Loopback"])
        self.assertTrue(any(b"Icy-MetaData: 1" in x for x in srv.requests[0]))

    def test_windows_strict_ffmpeg_falls_back_to_icy_and_outputs_pcm(self):
        if os.environ.get("SRB_REQUIRE_STRICT_ICY") != "1":
            self.skipTest("requires the packaged strict FFmpeg build")
        interval = 1024
        title = b"StreamTitle='MixFM - Loopback';"
        meta = b"\x02" + title.ljust(32, b"\x00")
        data = self.audio * 4
        # Repeat only enough source bytes to provide complete metadata intervals.
        data = data[:len(self.audio) * 4 // interval * interval]
        wire = b"".join(data[i:i + interval] + meta for i in range(0, len(data), interval))
        srv, url = self.server(b"ICY 200 OK", metaint=interval, body=wire, continuous=True)
        with self.assertLogs(level=logging.INFO) as log:
            self.assertEqual(self.play(url), "MixFM - Loopback")
        self.assertGreaterEqual(len(srv.requests), 2)
        self.assertTrue(any("Malformed HTTP status line" in x and "probando ICY" in x for x in log.output))
        self.assertTrue(any(b"ServiciosRadioBroadcaster" in x for x in srv.requests[1]))

    def test_legacy_client_rejects_other_statuses_and_invalid_metadata(self):
        for status, content_type, interval, error in (
            (b"ICY 404 Not Found", b"audio/mpeg", "none", http.client.BadStatusLine),
            (b"ICY 200 OK extra", b"audio/mpeg", "none", http.client.BadStatusLine),
            (b"OTHER 200 OK", b"audio/mpeg", "none", http.client.BadStatusLine),
            (b"HTTP/1.1 200 OK", b"audio/mpeg", "none", ValueError),
            (b"ICY 200 OK", b"text/html", "none", ValueError),
            (b"ICY 200 OK", b"audio/mpeg", "-1", ValueError),
            (b"ICY 200 OK", b"audio/mpeg", "99999999", ValueError),
        ):
            with self.subTest(status=status, content_type=content_type, interval=interval):
                _, url = self.server(status, content_type, metaint=interval)
                output = io.BytesIO()
                with self.assertRaises(error):
                    LegacyIcyFeed(legacy_source(url)).pump(output, self.fail)
                self.assertTrue(output.closed)

    def test_no_fallback_for_credentialed_or_proxied_urls(self):
        self.assertIsNone(legacy_source("http://someone:secret@127.0.0.1:8080/;"))
        self.assertIsNone(legacy_source("http://127.0.0.1:8080/;#fragment"))
        with patch.dict(os.environ, {"http_proxy": "http://127.0.0.1:1234"}):
            self.assertIsNone(legacy_source("http://127.0.0.1:8080/;"))
