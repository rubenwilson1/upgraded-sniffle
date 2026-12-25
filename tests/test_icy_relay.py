"""Loopback-only acceptance of a SHOUTcast v1 listener response."""
import datetime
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
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from stream_manager import PersistentURLStreamManager


class StreamServer(socketserver.ThreadingTCPServer):
    daemon_threads = True

    def get_request(self):
        sock, addr = super().get_request()
        sock.settimeout(5)
        if self.tls:
            try:
                sock = self.tls.wrap_socket(sock, server_side=True)
            except OSError as exc:
                self.tls_errors.append(str(exc))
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
        srv.tls_errors = []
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
        host = "localhost" if tls else "127.0.0.1"
        return srv, f"{'https' if tls else 'http'}://{host}:{srv.server_address[1]}/;"

    def play(self, url, ca_file=None):
        bus = CapturedBus()
        states = []
        def changed(state):
            states.append(state)
            if state == "live":
                relay.ready.set()
        relay = PersistentURLStreamManager(bus, changed)
        popen = subprocess.Popen
        def fixture_popen(args, *rest, **kwargs):
            if ca_file is not None:
                self.assertIn(url, args)
                i = args.index("-i")
                args = [*args[:i], "-tls_verify", "1", "-ca_file", str(ca_file), *args[i:]]
            return popen(args, *rest, **kwargs)
        with patch("stream_manager.find_ffmpeg", return_value=self.ffmpeg), patch("stream_manager.subprocess.Popen", side_effect=fixture_popen):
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
            # Trust only this ephemeral test CA in the test FFmpeg process.
            # Keep peer verification enabled and never change system trust.
            ca_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
            key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
            ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "SRB loopback test CA")])
            name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
            now = datetime.datetime.now(datetime.timezone.utc)
            def identity(subject, issuer, public_key):
                return (x509.CertificateBuilder().subject_name(subject).issuer_name(issuer)
                        .public_key(public_key).serial_number(x509.random_serial_number())
                        .not_valid_before(now - datetime.timedelta(minutes=5))
                        .not_valid_after(now + datetime.timedelta(days=1)))
            ca = (identity(ca_name, ca_name, ca_key.public_key())
                  .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
                  .sign(ca_key, hashes.SHA256()))
            cert = (identity(name, ca_name, key.public_key())
                    .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
                    .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), critical=False)
                    .sign(ca_key, hashes.SHA256()))
            ca_path, cert_path, key_path = (Path(tmp) / x for x in ("ca.pem", "cert.pem", "key.pem"))
            ca_path.write_bytes(ca.public_bytes(serialization.Encoding.PEM))
            cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
            key_path.write_bytes(key.private_bytes(serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.minimum_version = context.maximum_version = ssl.TLSVersion.TLSv1_2
            context.load_cert_chain(cert_path, key_path)
            for tls in (None, context):
                with self.subTest(https=bool(tls)):
                    srv, url = self.server(b"HTTP/1.1 200 OK", tls=tls, continuous=True)
                    try:
                        self.play(url, ca_file=ca_path if tls else None)
                    except AssertionError as err:
                        probe = subprocess.run([self.ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "debug",
                            "-rw_timeout", "5000000", *(["-tls_verify", "1", "-ca_file", str(ca_path)] if tls else []),
                            "-i", url, "-t", "1", "-f", "null", "-"],
                            capture_output=True, text=True, timeout=12)
                        raise AssertionError(f"{err}, TLS fixture={srv.tls_errors}, FFmpeg={probe.stderr[-6000:]}") from err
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
