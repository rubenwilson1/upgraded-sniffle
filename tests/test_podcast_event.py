import ast
import hashlib
import logging
import os
import sys
import tempfile
import threading
import types
import unittest
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET


FEED = b"""<?xml version="1.0"?>
<rss version="2.0"><channel><title>t</title>
<item><title>ep1</title><enclosure url="https://ejemplo.test/ep1.mp3" type="audio/mpeg" length="100"/></item>
</channel></rss>"""
FEED_SIN_AUDIO = b"""<?xml version="1.0"?>
<rss version="2.0"><channel><item><title>ep1</title></item></channel></rss>"""
MP3 = b"ID3\x04\x00\x00\x00\x00\x00\x10" + b"\x00" * 64
HTML = b"<html><head><title>403</title></head><body>denied</body></html>"


class _Resp:
    def __init__(self, data, url=""):
        self._data = data
        self._url = url
        self._pos = 0

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def geturl(self):
        return self._url

    def read(self, n=-1):
        if n is None or n < 0:
            n = len(self._data) - self._pos
        chunk = self._data[self._pos:self._pos + n]
        self._pos += len(chunk)
        return chunk


class _SyncThread:
    """Hilo falso que ejecuta el worker en el momento (test determinista)."""
    def __init__(self, target=None, daemon=None):
        self._target = target

    def start(self):
        self._target()


def _make_cls(data_dir):
    src = open("main_app.py", encoding="utf-8").read()
    tree = ast.parse(src)
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_download_podcast_event")
    fin = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_finish_podcast_download")
    ns = {
        "os": os, "sys": sys, "logging": logging,
        "threading": types.SimpleNamespace(Thread=_SyncThread),
        "tempfile": tempfile, "hashlib": hashlib, "urllib": urllib,
        "ET": ET, "DATA_DIR": data_dir, "VALID_AUDIO_EXTENSIONS": {".mp3", ".wav", ".ogg"},
    }
    exec("class _C:\n    " + ast.get_source_segment(src, fn).replace("\n", "\n    ")
         + "\n    " + ast.get_source_segment(src, fin).replace("\n", "\n    "), ns)
    return ns["_C"]


class PodcastEventTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.emitted = []
        self.logs = []
        cls = _make_cls(self.tmp.name)
        self.obj = cls.__new__(cls)
        self.obj.podcast_ready = types.SimpleNamespace(emit=self.emitted.append)
        handler = logging.Handler()
        handler.emit = lambda r: self.logs.append(r.getMessage())
        logging.getLogger("programme").addHandler(handler)
        self._handler = handler
        self._url_map = {}
        self._orig_urlopen = urllib.request.urlopen
        urllib.request.urlopen = lambda req, timeout=0: self._open(req)

    def tearDown(self):
        urllib.request.urlopen = self._orig_urlopen
        logging.getLogger("programme").removeHandler(self._handler)
        self.tmp.cleanup()

    def _open(self, req):
        url = req.full_url if hasattr(req, "full_url") else req
        if url not in self._url_map:
            raise OSError("url no mapeada: " + url)
        return _Resp(self._url_map[url], url)

    def _run(self, name="Hit Clubbin", feed_url="https://ejemplo.test/feed.xml"):
        ev = {"name": name, "param": feed_url, "action": "Reproducir podcast (RSS)"}
        self.obj._download_podcast_event(ev)
        return ev

    def test_descarga_ok_emite_ruta_y_registra_nombre(self):
        self._url_map = {"https://ejemplo.test/feed.xml": FEED, "https://ejemplo.test/ep1.mp3": MP3}
        self._run()
        self.assertEqual(len(self.emitted), 1)
        ev, path, error = self.emitted[0]
        self.assertEqual(error, "")
        self.assertTrue(os.path.isfile(path))
        with open(path, "rb") as f:
            self.assertEqual(f.read(), MP3)
        joined = "\n".join(self.logs)
        self.assertIn("Podcast: descargando feed: nombre=Hit Clubbin", joined)
        self.assertIn("Podcast descargado: nombre=Hit Clubbin", joined)

    def test_feed_que_no_es_rss_registra_error_con_nombre(self):
        self._url_map = {"https://ejemplo.test/feed.xml": HTML}
        self._run()
        ev, path, error = self.emitted[0]
        self.assertEqual(path, "")
        self.assertTrue(error)
        self.assertIn("Podcast: error al descargar: nombre=Hit Clubbin", "\n".join(self.logs))

    def test_feed_sin_episodio(self):
        self._url_map = {"https://ejemplo.test/feed.xml": FEED_SIN_AUDIO}
        self._run()
        ev, path, error = self.emitted[0]
        self.assertEqual(path, "")
        self.assertIn("sin episodio", error.lower())

    def test_episodio_que_no_es_audio_se_rechaza(self):
        self._url_map = {"https://ejemplo.test/feed.xml": FEED, "https://ejemplo.test/ep1.mp3": HTML}
        self._run()
        ev, path, error = self.emitted[0]
        self.assertEqual(path, "")
        self.assertIn("no es audio", error.lower())
        # no queda el archivo temporal
        self.assertEqual(os.listdir(os.path.join(self.tmp.name, "podcasts")), [])

    def test_episodio_ya_descargado_no_repite_descarga(self):
        self._url_map = {"https://ejemplo.test/feed.xml": FEED, "https://ejemplo.test/ep1.mp3": MP3}
        self._run()
        del self._url_map["https://ejemplo.test/ep1.mp3"]
        self.emitted.clear()
        self._run()
        ev, path, error = self.emitted[0]
        self.assertEqual(error, "")
        self.assertTrue(os.path.isfile(path))

    def test_prefetch_llena_cache_sin_emitir(self):
        self._url_map = {"https://ejemplo.test/feed.xml": FEED, "https://ejemplo.test/ep1.mp3": MP3}
        ev = {"name": "Hit Clubbin", "param": "https://ejemplo.test/feed.xml"}
        self.obj._download_podcast_event(dict(ev), prefetch=True)
        # la precarga no emite nada, pero deja el episodio en caché
        self.assertEqual(self.emitted, [])
        self.assertIn("Podcast: precargando episodio", "\n".join(self.logs))
        # al vencer el evento entra al instante desde caché, sin red para el episodio
        del self._url_map["https://ejemplo.test/ep1.mp3"]
        self._run()
        self.assertEqual(len(self.emitted), 1)
        self.assertEqual(self.emitted[0][2], "")

    def test_evento_que_vence_durante_prefetch_se_suma_a_la_descarga(self):
        self._url_map = {"https://ejemplo.test/feed.xml": FEED, "https://ejemplo.test/ep1.mp3": MP3}
        lanzadas = []
        real_thread = self.obj._download_podcast_event.__globals__["threading"].Thread
        class SlowThread:
            def __init__(self, target=None, daemon=None):
                self._target = target
            def start(self):
                lanzadas.append(self._target)
        self.obj._download_podcast_event.__globals__["threading"].Thread = SlowThread
        try:
            ev = {"name": "Hit Clubbin", "param": "https://ejemplo.test/feed.xml"}
            self.obj._download_podcast_event(dict(ev), prefetch=True)   # queda en curso
            self._run()                                                 # el evento vence a mitad
            self.assertEqual(len(lanzadas), 1)                          # no hay segunda descarga
            self.assertEqual(self.emitted, [])
            lanzadas[0]()                                               # termina la descarga
        finally:
            self.obj._download_podcast_event.__globals__["threading"].Thread = real_thread
        self.assertEqual(len(self.emitted), 1)                          # el evento se emite al terminar
        self.assertEqual(self.emitted[0][2], "")
        self.assertIn("se suma", "\n".join(self.logs))

    def test_prefetch_event_podcasts_solo_podcasts_proximos(self):
        src = open("main_app.py", encoding="utf-8").read()
        self.assertIn("def _prefetch_event_podcasts(self):", src)
        self.assertIn("timedelta(minutes=10)", src)
        self.assertIn('ev.get("action") == "Reproducir podcast (RSS)"', src)
        self.assertIn("self._prefetch_event_podcasts()", src)


if __name__ == "__main__":
    unittest.main()
