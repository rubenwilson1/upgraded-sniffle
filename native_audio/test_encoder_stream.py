"""Red de pruebas del streaming de encoders: servidores Shoutcast/Icecast
falsos por socket local y un ffmpeg de mentira (proceso eco), contra la clase
Encoder real de stream_encoder.py. Cubre handshake SOURCE/Icecast (petición,
códigos de aceptación y rechazo), el saludo Shoutcast v1 (contraseña, OK2,
cabeceras icy), el envío de audio de punta a punta, el corte del servidor en
caliente y el cierre limpio. Cada escenario se ejecuta dos veces: con la
sesión nativa de encoder_session.cpp y con el camino Python de respaldo."""
import base64
import os
import socket
import subprocess
import sys
import threading
import time
import types
import unittest

import numpy as np


def _stub_pyside6():
    try:
        from PySide6.QtCore import Qt  # noqa: F401
        from PySide6.QtGui import QIntValidator  # noqa: F401
        from PySide6.QtWidgets import QDialog  # noqa: F401
        return
    except Exception:
        pass
    # Puede convivir con el stub de otro test: amplía lo que falte sin pisarlo
    qt = sys.modules.get("PySide6") or types.ModuleType("PySide6")
    qtcore = sys.modules.get("PySide6.QtCore") or types.ModuleType("PySide6.QtCore")
    qtgui = sys.modules.get("PySide6.QtGui") or types.ModuleType("PySide6.QtGui")
    qtwidgets = sys.modules.get("PySide6.QtWidgets") or types.ModuleType("PySide6.QtWidgets")

    class _Dummy:
        def __init__(self, *args, **kwargs):
            pass

        def __getattr__(self, name):
            return lambda *args, **kwargs: None

    for name in ("QDialog", "QVBoxLayout", "QHBoxLayout", "QFormLayout",
                 "QLineEdit", "QComboBox", "QSpinBox", "QSlider", "QCheckBox",
                 "QPushButton", "QListWidget", "QGroupBox", "QDialogButtonBox",
                 "QMessageBox"):
        if not hasattr(qtwidgets, name):
            setattr(qtwidgets, name, type(name, (_Dummy,), {}))

    qt_cls = getattr(qtcore, "Qt", None)
    if qt_cls is None:
        class Qt:
            Horizontal = 1
            Vertical = 2

        qtcore.Qt = Qt
    if not hasattr(qtgui, "QIntValidator"):
        qtgui.QIntValidator = type("QIntValidator", (_Dummy,), {})
    qt.QtCore = qtcore
    qt.QtGui = qtgui
    qt.QtWidgets = qtwidgets
    sys.modules["PySide6"] = qt
    sys.modules["PySide6.QtCore"] = qtcore
    sys.modules["PySide6.QtGui"] = qtgui
    sys.modules["PySide6.QtWidgets"] = qtwidgets


_stub_pyside6()
sys.path.insert(0, __file__.rsplit("/", 2)[0])

import native_encoder  # noqa: E402
import stream_encoder  # noqa: E402
from stream_encoder import Encoder  # noqa: E402


ECHO_FFMPEG = (
    "import os\n"
    "while True:\n"
    "    data = os.read(0, 4096)\n"
    "    if not data:\n"
    "        break\n"
    "    os.write(1, data)\n"
)


def fake_ffmpeg(encoder):
    """Sustituye ffmpeg por un proceso eco: lo que entra por stdin sale por
    stdout, como haría el codificador (pero sin codificar)."""
    encoder._ffmpeg_proc = subprocess.Popen(
        [sys.executable, "-u", "-c", ECHO_FFMPEG],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, bufsize=0)


def no_peak_monitor(encoder):
    encoder._monitor = None


class FakeServer:
    """Servidor TCP mínimo: el primer cliente es la emisión (protocolo
    configurable, guarda lo recibido) y los siguientes son peticiones HTTP de
    metadatos, que quedan registradas y reciben un 200.
    mode='icecast' espera SOURCE y responde con una línea de estado;
    mode='shoutcast' lee la contraseña y responde OK2 o error."""

    def __init__(self, mode="icecast", status="HTTP/1.0 200 OK", password="secreto", only_http=False):
        self.mode = mode
        self.status = status
        self.password = password
        self.request = b""
        self.headers = b""
        self.stream = bytearray()
        self.metadata_requests = []
        self.only_http = only_http
        self.client = None
        self.error = None
        self._close_client = threading.Event()
        self._meta_lock = threading.Lock()
        self._srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._srv.bind(("127.0.0.1", 0))
        self._srv.listen(4)
        self.port = self._srv.getsockname()[1]
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _read_until(self, conn, marker, limit=16384):
        data = bytearray()
        while marker not in data and len(data) < limit:
            part = conn.recv(1024)
            if not part:
                break
            data.extend(part)
        return bytes(data)

    def _serve_stream(self, conn):
        try:
            if self.mode == "icecast":
                self.request = self._read_until(conn, b"\r\n\r\n")
                conn.sendall(self.status.encode("latin1") + b"\r\n\r\n")
                if not self.status.startswith("HTTP/1.0 200"):
                    conn.close()
                    return
            else:
                first = self._read_until(conn, b"\n")
                self.request = first
                if first.strip().decode("latin1") == self.password:
                    conn.sendall(b"OK2\r\n")
                    self.headers = self._read_until(conn, b"\r\n\r\n")
                else:
                    conn.sendall(b"invalid password\r\n")
                    conn.close()
                    return
            while not self._close_client.is_set():
                try:
                    part = conn.recv(4096)
                except socket.timeout:
                    continue
                except (ConnectionResetError, ConnectionAbortedError):
                    break  # el cliente cerró en caliente: fin normal del stream
                except BrokenPipeError as exc:
                    # shutdown(SHUT_RDWR) del banco puede coincidir con recv en Windows.
                    if self._close_client.is_set() and getattr(exc, "winerror", None) == 10058:
                        break
                    raise
                if not part:
                    break
                self.stream.extend(part)
        except Exception as exc:  # el test falla con el detalle
            self.error = exc
        finally:
            try:
                conn.close()
            except Exception:
                pass

    def _serve_http(self, conn):
        try:
            request = self._read_until(conn, b"\r\n\r\n")
            with self._meta_lock:
                self.metadata_requests.append(request)
            conn.sendall(b"HTTP/1.0 200 OK\r\nContent-Length: 2\r\n\r\nOK")
        except Exception as exc:
            self.error = exc
        finally:
            try:
                conn.close()
            except Exception:
                pass

    def _run(self):
        first = True
        while True:
            try:
                conn, _ = self._srv.accept()
            except OSError:
                return
            conn.settimeout(10.0)
            if first and not self.only_http:
                self.client = conn
                target = self._serve_stream
            else:
                target = self._serve_http
            first = False
            threading.Thread(target=target, args=(conn,), daemon=True).start()

    def close_client(self):
        self._close_client.set()
        try:
            if self.client is not None:
                self.client.shutdown(socket.SHUT_RDWR)
        except Exception:
            pass

    def stop(self):
        self.close_client()
        try:
            self._srv.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self._srv.close()
        self._thread.join(timeout=3)

    def wait_stream(self, count, timeout=10.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if len(self.stream) >= count:
                return True
            time.sleep(0.02)
        return False

    def wait_metadata(self, count=1, timeout=10.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with self._meta_lock:
                if len(self.metadata_requests) >= count:
                    return True
            time.sleep(0.02)
        return False


def make_encoder(server, server_type="Icecast Externo", **kwargs):
    kwargs.setdefault("host", "127.0.0.1")
    kwargs.setdefault("port", server.port)
    kwargs.setdefault("send_metadata", False)
    enc = Encoder(server_type=server_type, **kwargs)
    enc._start_ffmpeg_encoder = lambda: fake_ffmpeg(enc)
    enc._start_peak_monitor = lambda: no_peak_monitor(enc)
    return enc


def wait_for(predicate, timeout=10.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return False


class EncoderStreamScenarios:
    """Escenarios compartidos; las subclases eligen sesión nativa o respaldo."""
    force_fallback = False

    def setUp(self):
        self._restore_native = None
        if self.force_fallback and native_encoder.HAS_NATIVE:
            self._restore_native = native_encoder.HAS_NATIVE
            native_encoder.HAS_NATIVE = False

    def tearDown(self):
        if self._restore_native is not None:
            native_encoder.HAS_NATIVE = self._restore_native
        enc = getattr(self, "enc", None)
        if enc is not None:
            enc.disconnect(manual=True)
        srv = getattr(self, "srv", None)
        if srv is not None:
            srv.stop()
        srv = getattr(self, "srv", None)
        self.assertIsNone(getattr(srv, "error", None), getattr(srv, "error", None))

    def test_icecast_handshake_and_audio_flow(self):
        self.srv = FakeServer("icecast")
        self.enc = make_encoder(self.srv, name="Prueba", mount="/directo",
                                user="fuente", password="secreto", bitrate=96)
        ok, msg = self.enc.connect()
        self.assertTrue(ok, msg)
        text = self.srv.request.decode("latin1")
        self.assertIn("SOURCE /directo HTTP/1.0", text)
        auth = base64.b64encode(b"fuente:secreto").decode()
        self.assertIn(f"Authorization: Basic {auth}", text)
        self.assertIn("ice-name: Prueba", text)
        self.assertIn("ice-bitrate: 96", text)
        self.assertIn("Content-Type: audio/mpeg", text)
        block = (np.random.default_rng(1).standard_normal((512, 2)) * 0.2).astype(np.float32)
        for _ in range(5):
            self.enc.send_audio(block)
        # PCM s16le estéreo: 5 bloques x 512 tramas x 2 canales x 2 bytes
        self.assertTrue(self.srv.wait_stream(5 * 512 * 2 * 2), len(self.srv.stream))
        self.enc.disconnect(manual=True)
        self.assertFalse(self.enc.is_connected)

    def test_icecast_rejections_have_reasons(self):
        for status, fragment in (
            ("HTTP/1.0 401 Unauthorized", "Autenticación incorrecta"),
            ("HTTP/1.0 403 Forbidden", "Emisión prohibida"),
            ("HTTP/1.0 404 Not Found", "no encontrado"),
        ):
            with self.subTest(status=status):
                self.srv = FakeServer("icecast", status=status)
                self.enc = make_encoder(self.srv)
                ok, msg = self.enc.connect()
                self.assertFalse(ok)
                self.assertIn(fragment, msg)
                self.assertFalse(self.enc.is_connected)
                self.enc = None
                self.srv.stop()
                self.srv = None

    def test_icecast_invalid_response(self):
        self.srv = FakeServer("icecast", status="SERVIDOR ROTO")
        self.enc = make_encoder(self.srv)
        ok, msg = self.enc.connect()
        self.assertFalse(ok)
        self.assertIn("sin código", msg)

    def test_shoutcast_flow(self):
        self.srv = FakeServer("shoutcast", password="secreto")
        self.enc = make_encoder(self.srv, server_type="Shoutcast v1",
                                password="secreto", name="Radio Prueba", bitrate=64)
        self.enc.port = self.srv.port - 1  # Shoutcast v1: el campo es el puerto de escucha; la fuente va a +1
        ok, msg = self.enc.connect()
        self.assertTrue(ok, msg)
        self.assertTrue(wait_for(lambda: bool(self.srv.headers), 5))
        self.assertEqual(self.srv.request.strip().decode("latin1"), "secreto")
        headers = self.srv.headers.decode("latin1")
        self.assertIn("icy-name:Radio Prueba", headers)
        self.assertIn("icy-br:64", headers)
        self.assertIn("content-type:audio/mpeg", headers)
        block = np.zeros((256, 2), dtype=np.float32)
        for _ in range(4):
            self.enc.send_audio(block)
        self.assertTrue(self.srv.wait_stream(4 * 256 * 2 * 2))

    def test_shoutcast_wrong_password(self):
        self.srv = FakeServer("shoutcast", password="buena")
        self.enc = make_encoder(self.srv, server_type="Shoutcast v1", password="mala")
        self.enc.port = self.srv.port - 1
        ok, msg = self.enc.connect()
        self.assertFalse(ok)
        self.assertIn("Shoutcast", msg)
        self.assertFalse(self.enc.is_connected)

    def test_server_disconnect_mid_stream(self):
        self.srv = FakeServer("icecast")
        self.enc = make_encoder(self.srv)
        ok, msg = self.enc.connect()
        self.assertTrue(ok, msg)
        block = np.zeros((256, 2), dtype=np.float32)
        self.enc.send_audio(block)
        self.assertTrue(self.srv.wait_stream(256 * 2 * 2))
        self.srv.close_client()
        # El corte solo se nota al seguir emitiendo: el sendall acaba en error
        deadline = time.monotonic() + 10
        while self.enc.is_connected and time.monotonic() < deadline:
            self.enc.send_audio(block)
            time.sleep(0.05)
        self.assertFalse(self.enc.is_connected,
                         "el encoder no detectó el corte del servidor")
        self.assertTrue(self.enc.last_error)

    def test_disconnect_is_clean(self):
        self.srv = FakeServer("icecast")
        self.enc = make_encoder(self.srv)
        ok, _ = self.enc.connect()
        self.assertTrue(ok)
        self.enc.send_audio(np.zeros((128, 2), dtype=np.float32))
        self.enc.disconnect(manual=True)
        self.assertIsNone(self.enc._socket)
        self.assertIsNone(self.enc._session)
        self.assertIsNone(self.enc._ffmpeg_proc)
        self.assertIsNone(self.enc._feeder_thread)
        self.assertIsNone(self.enc._sender_thread)

    def test_connect_failure_unreachable(self):
        self.enc = make_encoder(types.SimpleNamespace(port=1))
        ok, msg = self.enc.connect()
        self.assertFalse(ok)
        self.assertFalse(self.enc.is_connected)
        self.enc = None


class EncoderStreamNativeTests(EncoderStreamScenarios, unittest.TestCase):
    """Con la sesión nativa de encoder_session.cpp."""
    force_fallback = False


class EncoderStreamFallbackTests(EncoderStreamScenarios, unittest.TestCase):
    """Con el camino Python de respaldo."""
    force_fallback = True


if __name__ == "__main__":
    unittest.main()
