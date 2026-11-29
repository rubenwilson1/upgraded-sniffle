"""Cadena experimental VST. La configuración debe ejecutarse fuera del hilo DSP."""
import logging
import sys
import threading
import os
import time
import numpy as np
from vst_bridge import VSTBridge, bridge_path

class VSTChain:
    def __init__(self):
        self._lock = threading.Lock()
        self._bridges = ()
        self.errors = []
        self.input_db = 0.0
        self.output_db = 0.0
        self.failure_callback = None
        self.peak_levels = (0.0, 0.0, 0.0, 0)
        self.peak_time = 0.0
        self.protect_peaks = False
        self.warning_db = -1.0
        self.warn_peaks = False
        self.last_warning_peak = 0.0
        self.last_warning_time = 0.0

    def reset_peaks(self):
        self.peak_levels = (0.0, 0.0, 0.0, 0)

    def _measure(self, input_peak, output):
        peak = float(np.max(np.abs(output))) if output.size else 0.0
        _, _, maximum, clips = self.peak_levels
        self.peak_levels = (input_peak, peak, max(maximum, peak), clips + int(peak >= 1.0))
        self.peak_time = time.monotonic()
        warning_peak = max(input_peak, peak)
        if self.warn_peaks and warning_peak >= 10 ** (self.warning_db / 20):
            self.last_warning_peak = warning_peak
            self.last_warning_time = self.peak_time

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
                import numpy as np
                for attempt in range(3):
                    bridge = VSTBridge(exe, path, rate, timeout=25.0)
                    try:
                        bridge.start()
                        bridge.process_block(np.zeros((1024, 2), dtype=np.float32))
                        if bridge.failed:
                            raise RuntimeError(bridge.last_error or "El anfitrión no respondió")
                        bridge.timeout = 0.040
                        new.append(bridge)
                        break
                    except Exception:
                        logging.getLogger(__name__).error("Error interno: %s en línea %s", sys.exc_info()[0].__name__, sys.exc_info()[2].tb_lineno if sys.exc_info()[2] else "?")
                        bridge.close()
                        if attempt == 2:
                            raise
                        time.sleep(attempt + 1)
            except Exception as exc:
                logging.getLogger(__name__).error("Error interno: %s en línea %s", sys.exc_info()[0].__name__, sys.exc_info()[2].tb_lineno if sys.exc_info()[2] else "?")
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
        if not any(not b.failed for b in bridges):
            return audio
        original = audio
        audio = audio * (10 ** (self.input_db / 20))
        input_peak = float(np.max(np.abs(audio))) if audio.size else 0.0
        for bridge in bridges:
            if not bridge.failed:
                audio = bridge.process_block(audio)
                if bridge.failed and self.failure_callback:
                    self.failure_callback(os.path.basename(bridge.plugin))
        if not any(not b.failed for b in bridges):
            return original
        output = audio * (10 ** (self.output_db / 20))
        self._measure(input_peak, output)
        if self.protect_peaks:
            ceiling = 10 ** (-1.0 / 20)
            peak = self.peak_levels[1]
            if peak > ceiling:
                output = output * (ceiling / peak)
        return output

    def close(self):
        with self._lock:
            old, self._bridges = self._bridges, ()
        for bridge in old:
            bridge.close()
