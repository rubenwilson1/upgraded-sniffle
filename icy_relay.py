"""Read a legacy SHOUTcast MP3 stream after FFmpeg rejects its HTTP status.

Only this client path accepts the exact legacy status. FFmpeg receives MP3,
not a URL or legacy headers, and all normal HTTP(S) still goes through FFmpeg.
"""
import http.client
import os
import re
import socket
from urllib.parse import urlsplit


class _ReplayStatusLine:
    def __init__(self, line, pipe):
        self.line = line
        self.pipe = pipe

    def readline(self, limit=-1):
        line, self.line = self.line, b""
        return line or self.pipe.readline(limit)

    def __getattr__(self, name):
        return getattr(self.pipe, name)


class LegacyIcyResponse(http.client.HTTPResponse):
    legacy_icy = False

    def _read_status(self):
        # The stdlib closes its response stream on a non-HTTP status line, so
        # recognise the one supported legacy status before handing it the line.
        pipe = self.fp
        line = pipe.readline(65537)
        if len(line) > 65536:
            raise http.client.LineTooLong("status line")
        if line == b"ICY 200 OK\r\n":
            self.legacy_icy = True
            return "HTTP/1.0", 200, "OK"
        replay = _ReplayStatusLine(line, pipe)
        self.fp = replay
        try:
            return super()._read_status()
        finally:
            if self.fp is replay:
                self.fp = pipe


def legacy_source(url):
    """Fallback only for direct, credential-free HTTP(S), without redirects."""
    try:
        parsed = urlsplit(url)
        if (parsed.scheme not in ("http", "https") or not parsed.hostname
                or parsed.username is not None or parsed.password is not None
                or parsed.fragment or any(ord(c) <= 32 or ord(c) == 127 for c in url)
                or any(os.environ.get(k) for k in ("http_proxy", "HTTP_PROXY", "https_proxy", "HTTPS_PROXY", "all_proxy", "ALL_PROXY"))):
            return None
        return parsed, parsed.port
    except ValueError:
        return None


class LegacyIcyFeed:
    """One upstream connection and one decoder pipe. No local listener."""

    def __init__(self, source):
        self.source = source
        self.socket = None
        self.closed = False

    def close(self):
        self.closed = True
        sock = self.socket
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            sock.close()

    def pump(self, output, on_title):
        """Copy original MP3 frames and remove in-band ICY metadata safely."""
        parsed, port = self.source
        factory = http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
        conn = factory(parsed.hostname, port, timeout=5)
        conn.response_class = LegacyIcyResponse
        try:
            if self.closed:
                return
            conn.connect()
            self.socket = conn.sock
            if self.closed:
                return
            target = parsed.path or "/"
            if parsed.query:
                target += "?" + parsed.query
            conn.request("GET", target, headers={"Icy-MetaData": "1", "Connection": "close", "User-Agent": "ServiciosRadioBroadcaster"})
            with conn.getresponse() as response:
                if not response.legacy_icy:
                    raise ValueError("la respuesta no es ICY 200 OK")
                if response.getheader("Content-Type", "").split(";", 1)[0].strip().lower() != "audio/mpeg":
                    raise ValueError("la respuesta ICY no es audio/mpeg")
                interval = response.getheader("icy-metaint")
                if interval is None:
                    remaining = interval = 0
                elif re.fullmatch(r"[0-9]{1,8}", interval) and 0 < int(interval) <= 16 * 1024 * 1024:
                    remaining = interval = int(interval)
                else:
                    raise ValueError("intervalo de metadatos ICY inválido")
                while not self.closed:
                    chunk = response.read1(min(4096, remaining) if interval else 4096)
                    if not chunk:
                        return
                    output.write(chunk)
                    output.flush()
                    if interval:
                        remaining -= len(chunk)
                        if not remaining:
                            length = response.read(1)
                            if not length:
                                return
                            metadata = response.read(length[0] * 16)
                            if len(metadata) != length[0] * 16:
                                return
                            match = re.search(rb"(?:^|;)StreamTitle='(.*?)';", metadata, re.DOTALL)
                            if match:
                                raw = match.group(1)[:512]
                                try:
                                    title = raw.decode("utf-8")
                                except UnicodeDecodeError:
                                    title = raw.decode("latin-1")
                                on_title("".join(c for c in title if c.isprintable()))
                            remaining = interval
        finally:
            conn.close()
            self.socket = None
            output.close()
