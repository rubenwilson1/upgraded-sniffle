"""Reload replaced certificate files without restarting distribution."""
import logging
import threading
from pathlib import Path

log = logging.getLogger(__name__)


class CertificateWatcher:
    def __init__(self, registry, entries, default_host=None):
        self.registry = registry
        self.entries = list(entries)
        self.default_host = default_host
        self.stop_event = threading.Event()
        self.thread = None

    def fingerprint(self):
        result = []
        for entry in self.entries:
            for field in ("certificate", "key"):
                path = Path(entry[field])
                stat = path.stat()
                result.append((str(path), stat.st_mtime_ns, stat.st_size))
        return tuple(result)

    def start(self):
        if self.thread and self.thread.is_alive():
            return
        self.stop_event.clear()
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def run(self):
        previous = None
        while not self.stop_event.is_set():
            try:
                current = self.fingerprint()
                if current != previous:
                    self.registry.replace(self.entries, self.default_host)
                    previous = current
                    log.info("Distribution TLS certificates reloaded")
            except Exception:
                log.warning("Certificate reload failed; retaining previous TLS contexts", exc_info=True)
            self.stop_event.wait(30)

    def stop(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=3)
