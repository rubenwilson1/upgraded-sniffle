"""Pruebas del servidor integrado nativo (native_audio/integrated_server.cpp).

Se saltan si la biblioteca srb_audio no trae srb_iserver_* (DLL antigua).
"""
import ctypes
import json
import socket
import time
import unittest

import native_mixer

_lib = getattr(native_mixer, "_lib", None)
_HAS = _lib is not None and hasattr(_lib, "srb_iserver_create")


def _bind():
    lib = _lib
    lib.srb_iserver_create.argtypes = [ctypes.c_char_p, ctypes.c_uint]
    lib.srb_iserver_create.restype = ctypes.c_void_p
    lib.srb_iserver_register_mount.argtypes = [
        ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p,
        ctypes.c_char_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_char_p]
    lib.srb_iserver_register_mount.restype = ctypes.c_int
    lib.srb_iserver_unregister_mount.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
    lib.srb_iserver_unregister_mount.restype = ctypes.c_int
    lib.srb_iserver_start.argtypes = [ctypes.c_void_p]
    lib.srb_iserver_start.restype = ctypes.c_int
    lib.srb_iserver_port.argtypes = [ctypes.c_void_p]
    lib.srb_iserver_port.restype = ctypes.c_uint
    lib.srb_iserver_stop.argtypes = [ctypes.c_void_p]
    lib.srb_iserver_stop.restype = None
    lib.srb_iserver_destroy.argtypes = [ctypes.c_void_p]
    lib.srb_iserver_destroy.restype = None
    lib.srb_iserver_set_title.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p]
    lib.srb_iserver_set_title.restype = ctypes.c_int
    lib.srb_iserver_broadcast.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_size_t]
    lib.srb_iserver_broadcast.restype = ctypes.c_int
    lib.srb_iserver_listener_count.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
    lib.srb_iserver_listener_count.restype = ctypes.c_int
    lib.srb_iserver_status.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t]
    lib.srb_iserver_status.restype = ctypes.c_int


def _read_head(sock):
    buf = b""
    while b"\r\n\r\n" not in buf:
        chunk = sock.recv(4096)
        if not chunk:
            break
        buf += chunk
    head, _, rest = buf.partition(b"\r\n\r\n")
    return head.decode("latin-1"), rest


def _read_exact(sock, n, rest=b""):
    buf = rest
    while len(buf) < n:
        chunk = sock.recv(65536)
        if not chunk:
            break
        buf += chunk
    return buf


@unittest.skipUnless(_HAS, "srb_audio sin servidor integrado nativo")
class IntegratedServerTests(unittest.TestCase):
    def setUp(self):
        _bind()
        self.h = _lib.srb_iserver_create(b"127.0.0.1", 0)
        self.assertTrue(self.h)
        self.mount(b"/radio", users=b"")
        self.assertEqual(_lib.srb_iserver_start(self.h), 1)
        self.port = _lib.srb_iserver_port(self.h)
        self.assertGreater(self.port, 0)
        self.socks = []

    def tearDown(self):
        for s in self.socks:
            try:
                s.close()
            except OSError:
                pass
        _lib.srb_iserver_stop(self.h)
        _lib.srb_iserver_destroy(self.h)

    def mount(self, name, max_listeners=100, auth=0, users=b"", codec=b"MP3"):
        self.assertEqual(_lib.srb_iserver_register_mount(
            self.h, name, codec, b"Mi radio", b"Variado", 128,
            max_listeners, auth, users), 1)

    def conn(self):
        s = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        self.socks.append(s)
        return s

    def get(self, path, headers=""):
        s = self.conn()
        s.sendall(("GET %s HTTP/1.0\r\n%s\r\n" % (path, headers)).encode())
        return s

    def wait_listeners(self, mount, n):
        for _ in range(100):
            if _lib.srb_iserver_listener_count(self.h, mount) == n:
                return
            time.sleep(0.05)
        self.fail("oyentes esperados %d, hay %d" % (
            n, _lib.srb_iserver_listener_count(self.h, mount)))

    def status(self):
        n = _lib.srb_iserver_status(self.h, None, 0)
        buf = ctypes.create_string_buffer(n + 1)
        _lib.srb_iserver_status(self.h, buf, n + 1)
        return json.loads(buf.value.decode("utf-8"))

    def test_unknown_mount_404(self):
        s = self.get("/nada")
        head, rest = _read_head(s)
        self.assertTrue(head.startswith("HTTP/1.0 404"))

    def test_bad_method_405(self):
        s = self.conn()
        s.sendall(b"DELETE /radio HTTP/1.0\r\n\r\n")
        head, _ = _read_head(s)
        self.assertTrue(head.startswith("HTTP/1.0 405"))

    def test_icecast_source_to_listener(self):
        src = self.conn()
        src.sendall(b"SOURCE /radio HTTP/1.0\r\ncontent-type: audio/ogg\r\nice-name: Prueba\r\n\r\n")
        head, _ = _read_head(src)
        self.assertTrue(head.startswith("HTTP/1.0 200"))
        lis = self.get("/radio")
        head, rest = _read_head(lis)
        self.assertTrue(head.startswith("HTTP/1.0 200 OK"), head)
        self.assertIn("Content-Type: audio/ogg", head)
        self.assertIn("icy-name: Prueba", head)
        self.wait_listeners(b"/radio", 1)
        payload = bytes(range(256)) * 20
        src.sendall(payload)
        got = _read_exact(lis, len(payload), rest)
        self.assertEqual(got[:len(payload)], payload)
        st = self.status()["icestats"]["source"][0]
        self.assertTrue(st["source_connected"])
        self.assertEqual(st["mount"], "/radio")
        self.assertEqual(st["listeners"], 1)
        self.assertGreaterEqual(st["bytes_received"], len(payload))
        src.close()
        for _ in range(100):
            if not self.status()["icestats"]["source"][0]["source_connected"]:
                break
            time.sleep(0.05)
        self.assertFalse(self.status()["icestats"]["source"][0]["source_connected"])

    def test_put_expect_continue(self):
        src = self.conn()
        src.sendall(b"PUT /radio HTTP/1.1\r\nExpect: 100-continue\r\n\r\n")
        head, _ = _read_head(src)
        self.assertTrue(head.startswith("HTTP/1.1 100"))

    def test_shoutcast_source(self):
        src = self.conn()
        src.sendall(b"secret\r\n")
        head = src.recv(100)
        self.assertTrue(head.startswith(b"OK2\r\n"))
        src.sendall(b"icy-name: x\r\n\r\nAUDIO")
        lis = self.get("/radio")
        _, rest = _read_head(lis)
        self.wait_listeners(b"/radio", 1)
        src.sendall(b"MORE")
        got = _read_exact(lis, 9, rest)
        self.assertEqual(got[:9], b"AUDIOMORE")

    def test_head_has_no_body_and_no_listener(self):
        s = self.conn()
        s.sendall(b"HEAD /radio HTTP/1.0\r\n\r\n")
        head, _ = _read_head(s)
        self.assertTrue(head.startswith("HTTP/1.0 200"))
        self.assertEqual(_lib.srb_iserver_listener_count(self.h, b"/radio"), 0)

    def test_burst_for_new_listener(self):
        self.assertEqual(_lib.srb_iserver_broadcast(self.h, b"/radio", b"ABCD", 4), 1)
        lis = self.get("/radio")
        _, rest = _read_head(lis)
        got = _read_exact(lis, 4, rest)
        self.assertEqual(got[:4], b"ABCD")

    def test_basic_auth(self):
        self.mount(b"/privado", auth=1, users=b"ana\tclave\n")
        s = self.get("/privado")
        head, _ = _read_head(s)
        self.assertTrue(head.startswith("HTTP/1.1 401"), head)
        self.assertIn('WWW-Authenticate: Basic realm="Mi radio"', head)
        bad = self.get("/privado", "Authorization: Basic YW5hOm1hbA==\r\n")
        head, _ = _read_head(bad)
        self.assertTrue(head.startswith("HTTP/1.1 401"))
        good = self.get("/privado", "Authorization: Basic YW5hOmNsYXZl\r\n")
        head, _ = _read_head(good)
        self.assertTrue(head.startswith("HTTP/1.0 200"), head)

    def test_max_listeners_503(self):
        self.mount(b"/uno", max_listeners=1)
        a = self.get("/uno")
        head, _ = _read_head(a)
        self.assertTrue(head.startswith("HTTP/1.0 200"))
        self.wait_listeners(b"/uno", 1)
        b = self.get("/uno")
        head, _ = _read_head(b)
        self.assertTrue(head.startswith("HTTP/1.0 503"), head)

    def test_status_json_endpoint(self):
        s = self.get("/status-json.xsl")
        head, rest = _read_head(s)
        self.assertTrue(head.startswith("HTTP/1.1 200"))
        length = int([l for l in head.split("\r\n") if l.lower().startswith("content-length")][0].split(":")[1])
        body = _read_exact(s, length, rest)
        data = json.loads(body.decode("utf-8"))
        self.assertEqual(data["icestats"]["source"][0]["mount"], "/radio")
        self.assertEqual(data["icestats"]["source"][0]["max_listeners"], 100)

    def test_icy_metadata_blocks(self):
        self.assertEqual(_lib.srb_iserver_set_title(self.h, b"/radio", b"Cancion 1"), 1)
        lis = self.get("/radio", "Icy-MetaData: 1\r\n")
        head, rest = _read_head(lis)
        self.assertIn("icy-metaint: 8192", head)
        self.wait_listeners(b"/radio", 1)
        audio = bytes([7]) * 8192
        _lib.srb_iserver_broadcast(self.h, b"/radio", audio, len(audio))
        buf = _read_exact(lis, 8192 + 1, rest)
        self.assertEqual(buf[:8192], audio)
        blocks = buf[8192]
        self.assertGreater(blocks, 0)
        head_len = 8193 + blocks * 16
        buf = _read_exact(lis, head_len, buf)
        self.assertTrue(buf[8193:head_len].startswith(b"StreamTitle='Cancion 1';"))
        # sin cambio de titulo el siguiente bloque es un solo byte 0
        _lib.srb_iserver_broadcast(self.h, b"/radio", audio, len(audio))
        buf = _read_exact(lis, head_len + 8192 + 1, buf)
        self.assertEqual(buf[head_len + 8192], 0)

    def test_new_source_replaces_old(self):
        a = self.conn()
        a.sendall(b"SOURCE /radio HTTP/1.0\r\n\r\n")
        _read_head(a)
        for _ in range(100):
            if self.status()["icestats"]["source"][0]["source_connected"]:
                break
            time.sleep(0.05)
        b = self.conn()
        b.sendall(b"SOURCE /radio HTTP/1.0\r\n\r\n")
        _read_head(b)
        a.settimeout(5)
        end = time.time() + 5
        closed = False
        while time.time() < end:
            try:
                if a.recv(10) == b"":
                    closed = True
                    break
            except OSError:
                closed = True
                break
        self.assertTrue(closed)
        self.assertTrue(self.status()["icestats"]["source"][0]["source_connected"])

    def test_tls_hello_is_closed_without_tls(self):
        s = self.conn()
        s.sendall(b"\x16\x03\x01\x00\x05hello")
        s.settimeout(5)
        try:
            self.assertEqual(s.recv(10), b"")
        except ConnectionResetError:
            pass

    def test_unregister_mount(self):
        self.mount(b"/otro")
        self.assertEqual(_lib.srb_iserver_unregister_mount(self.h, b"/otro"), 0)
        self.assertEqual(_lib.srb_iserver_unregister_mount(self.h, b"/radio"), 1)

    def test_stop_closes_listeners(self):
        lis = self.get("/radio")
        _read_head(lis)
        self.wait_listeners(b"/radio", 1)
        _lib.srb_iserver_stop(self.h)
        lis.settimeout(6)
        data = b"x"
        try:
            while data:
                data = lis.recv(4096)
        except OSError:
            pass
        self.assertEqual(data, b"")


if __name__ == "__main__":
    unittest.main()
