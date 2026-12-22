import ast
from collections import deque
from pathlib import Path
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
    def __init__(self, data, url="", headers=None):
        self._data = data
        self._url = url
        self._pos = 0
        self.headers = types.SimpleNamespace(get=(headers or {}).get)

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


def _make_cls(data_dir, registered):
    src = (Path(__file__).resolve().parents[1] / "main_app.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_download_podcast_event")
    fin = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_finish_podcast_download")
    prep = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_prepare_queued_hourly_podcast")
    dur = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_parse_feed_duration")
    probe = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_probe_remote_mp3_duration")
    kbps = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_mp3_bitrate_kbps")
    ns = {
        "os": os, "sys": sys, "logging": logging,
        "threading": types.SimpleNamespace(Thread=_SyncThread),
        "tempfile": tempfile, "hashlib": hashlib, "urllib": urllib,
        "ET": ET, "DATA_DIR": data_dir, "VALID_AUDIO_EXTENSIONS": {".mp3", ".wav", ".ogg"},
    }
    # Mirror the actual top-level import bindings. Earlier fixtures invented
    # a `player` module global that does not exist in the shipped executable.
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.module == "player":
            for imported in node.names:
                if imported.name == "register_stream_duration":
                    ns[imported.asname or imported.name] = registered.__setitem__
    exec(ast.get_source_segment(src, kbps), ns)
    exec(ast.get_source_segment(src, dur), ns)
    exec(ast.get_source_segment(src, probe), ns)
    exec("class _C:\n    " + ast.get_source_segment(src, fn).replace("\n", "\n    ")
         + "\n    " + ast.get_source_segment(src, fin).replace("\n", "\n    ")
         + "\n    " + ast.get_source_segment(src, prep).replace("\n", "\n    "), ns)
    return ns["_C"]


class PodcastEventTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.emitted = []
        self.logs = []
        self.registered = {}
        self.opened = []
        cls = _make_cls(self.tmp.name, self.registered)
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
        self.opened.append(url)
        if url not in self._url_map:
            raise OSError("url no mapeada: " + url)
        return _Resp(self._url_map[url], url, headers={"Content-Range": "bytes 0-65535/120586240"})

    def _run(self, name="Hit Clubbin", feed_url="https://ejemplo.test/feed.xml", download=False):
        ev = {"name": name, "param": feed_url, "action": "Reproducir podcast (RSS)"}
        if download:
            ev["podcast_download"] = True
        self.obj._download_podcast_event(ev)
        return ev

    def test_descarga_ok_emite_ruta_y_registra_nombre(self):
        self._url_map = {"https://ejemplo.test/feed.xml": FEED, "https://ejemplo.test/ep1.mp3": MP3}
        self._run(download=True)
        self.assertEqual(len(self.emitted), 1)
        ev, path, error = self.emitted[0]
        self.assertEqual(error, "")
        self.assertTrue(os.path.isfile(path))
        with open(path, "rb") as f:
            self.assertEqual(f.read(), MP3)
        joined = "\n".join(self.logs)
        self.assertIn("Podcast: descargando feed: nombre=Hit Clubbin", joined)
        self.assertIn("Podcast descargado: nombre=Hit Clubbin", joined)

    def test_incomplete_download_is_not_emitted_or_cached(self):
        def only_partial(req,timeout=0):
            url = req.full_url
            if url.endswith('.xml'):
                return _Resp(FEED,url)
            return _Resp(MP3,url,headers={'Content-Length':str(len(MP3)*2)})
        urllib.request.urlopen = only_partial
        self._run(download=True)
        _,path,error = self.emitted[0]
        self.assertEqual(path,'')
        self.assertIn('Descarga incompleta',error)
        self.assertFalse(list((Path(self.tmp.name)/'podcasts').iterdir()))

    def test_same_feed_does_not_join_stream_to_inflight_download(self):
        feed = 'https://ejemplo.test/feed.xml'
        new_key = (feed,True)
        self.obj._podcast_inflight = {new_key:[]}
        self._url_map = {feed:FEED,'https://ejemplo.test/ep1.mp3':MP3}
        self._run(download=False,feed_url=feed)
        self.assertEqual(len(self.emitted),1)
        self.assertTrue(self.emitted[0][1].startswith('stream+'))
        self.assertEqual(self.obj._podcast_inflight,{new_key:[]})
        self._run(download=True,feed_url=feed)
        self.assertEqual(len(self.emitted),1)
        self.assertEqual(len(self.obj._podcast_inflight[new_key]),1)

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
        self._run(download=True)
        ev, path, error = self.emitted[0]
        self.assertEqual(path, "")
        self.assertIn("no es audio", error.lower())
        # no queda el archivo temporal
        self.assertEqual(os.listdir(os.path.join(self.tmp.name, "podcasts")), [])

    def test_episodio_ya_descargado_no_repite_descarga(self):
        self._url_map = {"https://ejemplo.test/feed.xml": FEED, "https://ejemplo.test/ep1.mp3": MP3}
        self._run(download=True)
        del self._url_map["https://ejemplo.test/ep1.mp3"]
        self.emitted.clear()
        self._run(download=True)
        ev, path, error = self.emitted[0]
        self.assertEqual(error, "")
        self.assertTrue(os.path.isfile(path))

    def test_prefetch_llena_cache_sin_emitir(self):
        self._url_map = {"https://ejemplo.test/feed.xml": FEED, "https://ejemplo.test/ep1.mp3": MP3}
        ev = {"name": "Hit Clubbin", "param": "https://ejemplo.test/feed.xml", "podcast_download": True}
        self.obj._download_podcast_event(dict(ev), prefetch=True)
        # la precarga no emite nada, pero deja el episodio en caché
        self.assertEqual(self.emitted, [])
        self.assertIn("Podcast: precargando episodio", "\n".join(self.logs))
        # al vencer el evento entra al instante desde caché, sin red para el episodio
        del self._url_map["https://ejemplo.test/ep1.mp3"]
        self._run(download=True)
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
            ev = {"name": "Hit Clubbin", "param": "https://ejemplo.test/feed.xml", "podcast_download": True}
            self.obj._download_podcast_event(dict(ev), prefetch=True)   # queda en curso
            self._run(download=True)                                    # el evento vence a mitad
            self.assertEqual(len(lanzadas), 1)                          # no hay segunda descarga
            self.assertEqual(self.emitted, [])
            lanzadas[0]()                                               # termina la descarga
        finally:
            self.obj._download_podcast_event.__globals__["threading"].Thread = real_thread
        self.assertEqual(len(self.emitted), 1)                          # el evento se emite al terminar
        self.assertEqual(self.emitted[0][2], "")
        self.assertIn("se suma", "\n".join(self.logs))

    def test_prefetch_event_podcasts_solo_podcasts_proximos(self):
        src = (Path(__file__).resolve().parents[1] / "main_app.py").read_text(encoding="utf-8")
        self.assertIn("def _prefetch_event_podcasts(self):", src)
        self.assertIn("timedelta(minutes=10)", src)
        self.assertIn('ev.get("action") == "Reproducir podcast (RSS)"', src)
        self.assertIn('ev.get("podcast_download")', src)
        self.assertIn("self._prefetch_event_podcasts()", src)

    def test_streaming_por_defecto_emite_url_sin_descargar(self):
        feed = b"""<?xml version="1.0"?>
<rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd"><channel>
<item><title>ep1</title><itunes:duration>02:00:01</itunes:duration>
<enclosure url="https://ejemplo.test/ep1.mp3" type="audio/mpeg" length="100"/></item>
</channel></rss>"""
        self._url_map = {"https://ejemplo.test/feed.xml": feed}
        self._run()
        self.assertEqual(len(self.emitted), 1)
        ev, path, error = self.emitted[0]
        self.assertEqual(error, "")
        self.assertEqual(path, "stream+https://ejemplo.test/ep1.mp3")
        # la duración del feed queda registrada para fundidos y solape
        self.assertEqual(self.registered.get("https://ejemplo.test/ep1.mp3"), 7201.0)
        # no se ha pedido el episodio: nada se descarga a disco
        self.assertNotIn("https://ejemplo.test/ep1.mp3", self.opened)
        self.assertIn("Podcast en streaming: nombre=Hit Clubbin", "\n".join(self.logs))

    def test_streaming_sin_duracion_en_feed_estima_por_cabecera(self):
        cabecera_mp3 = b"\xff\xfb\x90\x00" + b"\x00" * 200
        self._url_map = {"https://ejemplo.test/feed.xml": FEED,
                         "https://ejemplo.test/ep1.mp3": cabecera_mp3}
        self._run()
        ev, path, error = self.emitted[0]
        self.assertEqual(path, "stream+https://ejemplo.test/ep1.mp3")
        # 120586240 bytes a 128 kbps
        self.assertAlmostEqual(self.registered["https://ejemplo.test/ep1.mp3"], 120586240 * 8 / 128000, places=1)

    def test_feed_con_duracion_deja_el_podcast_en_cola_listo_para_sonar(self):
        feed = FEED.replace(b'<rss version="2.0">',
            b'<rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd">')
        feed = feed.replace(b'<title>ep1</title>', b'<title>ep1</title><itunes:duration>3600</itunes:duration>')
        url = "https://ejemplo.test/feed.xml"
        self._url_map = {url: feed}
        event = dict(name="Programa de prueba", param=url,
                     action="Reproducir podcast (RSS)", _podcast_wait=object())
        bulletin = {"name": "boletín siguiente"}
        self.obj._pending_scheduled_events = deque((event, bulletin))
        self.obj._event_wait_expired = lambda ev: False
        self.obj._download_podcast_event(event)
        self.assertEqual(len(self.emitted), 1)
        self.assertEqual(self.emitted[0][2], "")
        self.obj._finish_podcast_download(self.emitted[0])
        ready = self.obj._pending_scheduled_events[0]
        self.assertEqual(ready["action"], "Reproducir Archivo de Audio...")
        self.assertEqual(ready["param"], "stream+https://ejemplo.test/ep1.mp3")
        self.assertNotIn("_podcast_wait", ready)
        self.assertIs(self.obj._pending_scheduled_events[1], bulletin)
        self.assertEqual(self.registered, {"https://ejemplo.test/ep1.mp3": 3600.0})
        self.assertEqual(self.opened, [url])
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "podcasts")))

    def test_hourly_rss_prepares_only_head_once_and_keeps_ticket_in_place(self):
        head=dict(action="Reproducir podcast (RSS)", kind="Normal", _informativo_due=True,
                  param="https://ejemplo.test/feed.xml")
        next_event={'name':'No se mueve este evento'}
        self.obj._pending_scheduled_events=deque([head,next_event])
        self.obj._protected_hourly_voice=(types.SimpleNamespace(cue_anchor_from_eof=lambda token: .7),12)
        self.obj._pending_event_dispatch_blocker=lambda **kwargs:None
        self.obj._event_wait_expired=lambda ev:False
        calls=[]
        self.obj._download_podcast_event=calls.append
        self.obj._prepare_queued_hourly_podcast()
        self.obj._prepare_queued_hourly_podcast()
        self.assertEqual(len(calls),1)
        self.assertIs(self.obj._pending_scheduled_events[0],head)
        self.assertIs(self.obj._pending_scheduled_events[1],next_event)
        self.assertIs(head['_podcast_wait'],calls[0]['_podcast_wait'])
        # A slow result cannot insert a fresh play after this pass expired.
        self.obj._pending_scheduled_events.popleft()
        self.obj._finish_podcast_download((calls[0], 'stream+http://127.0.0.1/synthetic', ''))
        self.assertEqual(list(self.obj._pending_scheduled_events),[next_event])

    def test_hourly_rss_skips_expired_or_exclusive_rows_and_unmarked_voice(self):
        prepare=self.obj._prepare_queued_hourly_podcast
        self.obj._pending_event_dispatch_blocker=lambda **kwargs:None
        for case in ('expired','overlay','immediate','remote','unmarked','not_news','disabled'):
            with self.subTest(case=case):
                item=dict(action="Reproducir podcast (RSS)", kind="Normal", _informativo_due=True,
                          param="https://ejemplo.test/feed.xml")
                if case=='overlay':item['kind']='Superpuesto'
                if case=='immediate':item['immediate']=True
                if case=='not_news':item['_informativo_due']=False
                if case=='disabled':item['disabled']=True
                self.obj._pending_scheduled_events=deque([item])
                self.obj._protected_hourly_voice=(types.SimpleNamespace(cue_anchor_from_eof=lambda token: None if case=='unmarked' else .7),12)
                self.obj._event_wait_expired=lambda ev:case=='expired'
                self.obj._pending_event_dispatch_blocker=lambda **kw:'recepción automática' if case=='remote' else None
                def unexpected(*_): self.fail('Se preparó RSS fuera de su turno')
                self.obj._download_podcast_event=unexpected
                prepare()
                self.assertNotIn('_podcast_wait',item)

    def test_parse_feed_duration(self):
        src = (Path(__file__).resolve().parents[1] / "main_app.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_parse_feed_duration")
        ns = {}
        exec(ast.get_source_segment(src, fn), ns)
        parse = ns["_parse_feed_duration"]
        self.assertEqual(parse("02:00:01"), 7201.0)
        self.assertEqual(parse("07:30"), 450.0)
        self.assertEqual(parse("3600"), 3600.0)
        self.assertIsNone(parse(""))
        self.assertIsNone(parse("no es una duracion"))
        self.assertIsNone(parse("0"))


if __name__ == "__main__":
    unittest.main()
