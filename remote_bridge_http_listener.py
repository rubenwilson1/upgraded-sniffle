"""Independent dual-protocol TCP listener for HTTP distribution."""
import logging
import socket
import threading
from concurrent.futures import ThreadPoolExecutor

from remote_bridge_http_tls import detect_tls

log = logging.getLogger(__name__)


class DistributionListener:
    def __init__(self, host, port, certificates, handler, max_clients=256):
        self.host = host
        self.port = int(port)
        self.certificates = certificates
        self.handler = handler
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._clients = set()
        self._slots = threading.BoundedSemaphore(max_clients)
        self._pool = ThreadPoolExecutor(max_workers=max_clients)
        self._socket = None
        self._thread = None

    def start(self):
        if self._thread is not None:
            raise RuntimeError("Listener already started")
        self._socket = socket.create_server((self.host, self.port), backlog=128)
        self._socket.settimeout(0.5)
        self._thread = threading.Thread(target=self._accept, daemon=True)
        self._thread.start()

    def _accept(self):
        while not self._stop.is_set():
            try:
                connection, address = self._socket.accept()
            except socket.timeout:
                continue
            except OSError:
                if not self._stop.is_set():
                    log.exception("Distribution accept failed")
                break
            if not self._slots.acquire(blocking=False):
                connection.close()
                continue
            with self._lock:
                self._clients.add(connection)
            self._pool.submit(self._serve, connection, address)

    def _serve(self, raw, address):
        connection = raw
        try:
            raw.settimeout(10)
            secure = detect_tls(raw)
            if secure:
                connection = self.certificates.wrap(raw)
                with self._lock:
                    self._clients.discard(raw)
                    self._clients.add(connection)
                if self._stop.is_set():
                    return
            self.handler(connection, address, secure)
        except (OSError, EOFError):
            log.debug("Distribution connection closed", exc_info=True)
        except Exception:
            log.exception("Distribution handler failed")
        finally:
            connection.close()
            raw.close()
            with self._lock:
                self._clients.discard(raw)
                self._clients.discard(connection)
            self._slots.release()

    def stop(self):
        self._stop.set()
        if self._socket is not None:
            self._socket.close()
        if self._thread is not None:
            self._thread.join()
        with self._lock:
            clients = list(self._clients)
        for connection in clients:
            try:
                connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            connection.close()
        self._pool.shutdown(wait=True)
