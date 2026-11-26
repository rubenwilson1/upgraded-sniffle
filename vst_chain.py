"""Cadena experimental VST. La configuración debe ejecutarse fuera del hilo DSP."""
import threading
import os
from vst_bridge import VSTBridge, bridge_path

class VSTChain:
    def __init__(self):
        self._lock = threading.Lock()
        self._bridges = ()
        self.errors = []

    def configure(self, entries, base, rate=44100):
        new = []
        errors = []
        for entry in entries:
            if not entry.get("enabled", False):
                continue
            bridge = None
            try:
                path = entry["path"]
                exe = bridge_path(base, int(entry["bits"]))
                if not os.path.isfile(exe) or not os.path.exists(path):
                    raise FileNotFoundError("Plugin o puente no disponible")
                bridge = VSTBridge(exe, path, rate, timeout=15.0)
                bridge.start()
                # Calentar y validar antes de incorporar a la cadena.
                import numpy as np
                bridge.process_block(np.zeros((1024, 2), dtype=np.float32))
                if bridge.failed:
                    raise RuntimeError("El anfitrión no respondió")
                bridge.timeout = 0.015
                new.append(bridge)
            except Exception as exc:
                if bridge is not None:
                    bridge.close()
                errors.append((entry.get("path", ""), str(exc)))
        with self._lock:
            old, self._bridges = self._bridges, tuple(new)
            self.errors = errors
        for bridge in old:
            bridge.close()
        return errors

    def has_active(self):
        with self._lock:
            return any(not b.failed for b in self._bridges)

    def process(self, audio):
        with self._lock:
            bridges = self._bridges
        for bridge in bridges:
            if not bridge.failed:
                audio = bridge.process_block(audio)
        return audio

    def close(self):
        with self._lock:
            old, self._bridges = self._bridges, ()
        for bridge in old:
            bridge.close()
