"""Pruebas de la sesión nativa de encoder (encoder_session.cpp) contra la red
falsa de test_encoder_stream: handshake Icecast/Shoutcast, bombeo del audio
codificado desde una tubería, corte del servidor en caliente, cierre limpio y
actualización de metadatos por HTTP. Se saltan si falta la biblioteca nativa."""
import base64
import os
import sys
import threading
import time
import unittest

sys.path.insert(0, __file__.rsplit("/", 2)[0])

try:
    from test_encoder_stream import FakeServer, wait_for
except ImportError:
    from native_audio.test_encoder_stream import FakeServer, wait_for

import native_encoder  # noqa: E402


@unittest.skipUnless(native_encoder.HAS_NATIVE, "sin biblioteca nativa")
class NativeEncoderSessionTests(unittest.TestCase):
    def tearDown(self):
        session = getattr(self, "session", None)
        if session is not None:
            session.close()
        srv = getattr(self, "srv", None)
        if srv is not None:
            srv.stop()
        srv = getattr(self, "srv", None)
        self.assertIsNone(getattr(srv, "error", None), getattr(srv, "error", None))

    def open_icecast(self, status="HTTP/1.0 200 OK", **kwargs):
        self.srv = FakeServer("icecast", status=status)
        self.session = native_encoder.NativeSession(shoutcast=False)
        params = dict(host="127.0.0.1", port=self.srv.port, user="fuente",
                      password="secreto", mount="/directo", name="Prueba",
                      content_type="audio/mpeg", bitrate=96, sample_rate=44100,
                      channels=2)
        params.update(kwargs)
        return self.session.open(**params)

    def test_icecast_open_sends_source_request(self):
        ok, code, error = self.open_icecast()
        self.assertTrue(ok, error)
        text = self.srv.request.decode("latin1")
        self.assertIn("SOURCE /directo HTTP/1.0", text)
        auth = base64.b64encode("fuente:secreto".encode("utf-8")).decode()
        self.assertIn(f"Authorization: Basic {auth}", text)
        self.assertIn("User-Agent: RadioBroadcaster/1.0", text)
        self.assertIn("Content-Type: audio/mpeg", text)
        self.assertIn("ice-name: Prueba", text)
        self.assertIn("ice-bitrate: 96", text)
        self.assertIn("ice-audio-info: bitrate=96;samplerate=44100;channels=2", text)
        self.assertIn("ice-public: 1", text)
        self.assertTrue(self.session.is_connected())

    def test_icecast_rejections_report_code(self):
        for status, expected in (
            ("HTTP/1.0 401 Unauthorized", 401),
            ("HTTP/1.0 403 Forbidden", 403),
            ("HTTP/1.0 404 Not Found", 404),
        ):
            with self.subTest(status=status):
                ok, code, error = self.open_icecast(status=status)
                self.assertFalse(ok)
                self.assertEqual(code, expected)
                self.assertFalse(self.session.is_connected())
                self.session.close()
                self.session = None
                self.srv.stop()
                self.srv = None

    def test_icecast_invalid_response_reports_no_code(self):
        ok, code, error = self.open_icecast(status="SERVIDOR ROTO")
        self.assertFalse(ok)
        self.assertIsNone(code)

    def test_unreachable_port_fails_with_error_text(self):
        self.session = native_encoder.NativeSession(shoutcast=False)
        ok, code, error = self.session.open(
            host="127.0.0.1", port=1, user="u", password="p", mount="/x",
            name="n", content_type="audio/mpeg", bitrate=96, sample_rate=44100,
            channels=2, connect_timeout=2.0)
        self.assertFalse(ok)
        self.assertIsNone(code)
        self.assertTrue(error)

    def test_shoutcast_open_flow(self):
        self.srv = FakeServer("shoutcast", password="secreto")
        self.session = native_encoder.NativeSession(shoutcast=True)
        ok, code, error = self.session.open(
            host="127.0.0.1", port=self.srv.port, user="", password="secreto",
            mount="/", name="Radio Prueba", content_type="audio/mpeg", bitrate=64,
            sample_rate=44100, channels=2)
        self.assertTrue(ok, error)
        self.assertTrue(wait_for(lambda: bool(self.srv.headers), 5))
        self.assertEqual(self.srv.request.strip().decode("latin1"), "secreto")
        headers = self.srv.headers.decode("latin1")
        self.assertIn("icy-name:Radio Prueba", headers)
        self.assertIn("icy-genre:Various", headers)
        self.assertIn("icy-pub:1", headers)
        self.assertIn("icy-br:64", headers)
        self.assertIn("content-type:audio/mpeg", headers)

    def test_shoutcast_wrong_password_rejected(self):
        self.srv = FakeServer("shoutcast", password="buena")
        self.session = native_encoder.NativeSession(shoutcast=True)
        ok, code, error = self.session.open(
            host="127.0.0.1", port=self.srv.port, user="", password="mala",
            mount="/", name="n", content_type="audio/mpeg", bitrate=64,
            sample_rate=44100, channels=2)
        self.assertFalse(ok)
        self.assertFalse(self.session.is_connected())

    def _pump_in_thread(self, pipe_read):
        outcome = {}

        def run():
            try:
                self.session.pump(pipe_read, lambda address, size: True)
                outcome["stopped"] = True
            except EOFError:
                outcome["eof"] = True
            except OSError as exc:
                outcome["error"] = exc

        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        return outcome, thread

    def test_pump_delivers_audio_bytes(self):
        ok, _, error = self.open_icecast()
        self.assertTrue(ok, error)
        read_fd, write_fd = os.pipe()
        pipe_read = os.fdopen(read_fd, "rb", buffering=0)
        payload = bytes(range(256)) * 8 * 5  # 10240 bytes, 5 bloques de 2048
        outcome, thread = self._pump_in_thread(pipe_read)
        try:
            os.write(write_fd, payload)
            self.assertTrue(self.srv.wait_stream(len(payload)), len(self.srv.stream))
            self.assertEqual(bytes(self.srv.stream[:len(payload)]), payload)
        finally:
            os.close(write_fd)
            thread.join(timeout=10)
        self.assertTrue(outcome.get("eof"), outcome)

    def test_pump_detects_server_disconnect(self):
        ok, _, error = self.open_icecast()
        self.assertTrue(ok, error)
        read_fd, write_fd = os.pipe()
        pipe_read = os.fdopen(read_fd, "rb", buffering=0)
        outcome, thread = self._pump_in_thread(pipe_read)
        try:
            os.write(write_fd, b"\x00" * 2048)
            self.assertTrue(self.srv.wait_stream(2048))
            self.srv.close_client()
            # Seguir emitiendo hasta que el envío falle
            deadline = time.monotonic() + 10
            while "error" not in outcome and time.monotonic() < deadline:
                try:
                    os.write(write_fd, b"\x00" * 2048)
                except OSError:
                    break
                time.sleep(0.05)
            thread.join(timeout=10)
        finally:
            try:
                os.close(write_fd)
            except OSError:
                pass
            thread.join(timeout=10)
        self.assertIn("error", outcome)

    def test_close_is_clean(self):
        ok, _, error = self.open_icecast()
        self.assertTrue(ok, error)
        self.session.close()
        self.assertFalse(self.session.is_connected())

    def test_metadata_icecast(self):
        self.srv = FakeServer("icecast", only_http=True)
        sent = native_encoder.metadata_update(
            False, host="127.0.0.1", port=self.srv.port, user="fuente",
            password="secreto", mount="/directo", title="Canción Nº 1")
        self.assertTrue(sent)
        self.assertTrue(self.srv.wait_metadata())
        request = self.srv.metadata_requests[0].decode("latin1")
        self.assertIn("GET /admin/metadata?", request)
        self.assertIn("mount=%2Fdirecto", request)
        self.assertIn("mode=updinfo", request)
        self.assertIn("song=Canci%C3%B3n+N%C2%BA+1", request)
        auth = base64.b64encode("fuente:secreto".encode("utf-8")).decode()
        self.assertIn(f"Authorization: Basic {auth}", request)

    def test_metadata_shoutcast(self):
        self.srv = FakeServer("icecast", only_http=True)
        sent = native_encoder.metadata_update(
            True, host="127.0.0.1", port=self.srv.port, user="",
            password="secreto", mount="/", title="Tema & Más")
        self.assertTrue(sent)
        self.assertTrue(self.srv.wait_metadata())
        request = self.srv.metadata_requests[0].decode("latin1")
        self.assertIn("GET /admin.cgi?", request)
        self.assertIn("pass=secreto", request)
        self.assertIn("mode=updinfo", request)
        self.assertIn("song=Tema+%26+M%C3%A1s", request)
        self.assertIn("User-Agent: Mozilla/5.0", request)


if __name__ == "__main__":
    unittest.main()
