"""Cadena experimental VST. La configuración debe ejecutarse fuera del hilo DSP."""
import logging
import sys
import threading
import os
import time
import numpy as np
from vst_bridge import VSTBridge, bridge_path
from native_mixer import peak_level, scale_audio, vst_output
import native_vst

class VSTChain:
    def __init__(self):
        self._lock = threading.Lock()
        self._bridges = ()
        self._nchain = native_vst.create_chain()  # None = camino Python
        self._ngains = None
        self._nseen_failed = 0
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

    def _measure(self, input_peak, peak):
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
                        bridge._spec = (exe, path, rate)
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
        self._rebuild_native()
        for bridge in old:
            bridge.close()
        return errors

    def _restart_async(self, bridge):
        """Reinicia un puente caido sin tocar el hilo de audio. Avisa solo si fallan 3 intentos."""
        spec = getattr(bridge, "_spec", None)
        if spec is None or getattr(bridge, "_restarting", False):
            return
        bridge._restarting = True
        detail = bridge.last_detail or bridge.last_error
        def work():
            log = logging.getLogger(__name__)
            log.warning("VST %s caido (%s); reiniciando", bridge.plugin, detail)
            last = detail
            for attempt in range(3):
                time.sleep(2 * (attempt + 1))
                with self._lock:
                    if bridge not in self._bridges:
                        return
                fresh = VSTBridge(spec[0], spec[1], spec[2], timeout=25.0)
                try:
                    fresh.start()
                    fresh.process_block(np.zeros((1024, 2), dtype=np.float32))
                    if fresh.failed:
                        raise RuntimeError(fresh.last_detail or fresh.last_error or "sin respuesta")
                    fresh.timeout = 0.040
                    fresh._spec = spec
                    with self._lock:
                        if bridge not in self._bridges:
                            fresh.close()
                            return
                        index = self._bridges.index(bridge)
                        self._bridges = tuple(fresh if b is bridge else b for b in self._bridges)
                    if self._nchain is not None and getattr(fresh, "_nb", None) is not None:
                        native_vst.chain_replace(self._nchain, index, fresh._nb)
                        self._nseen_failed &= ~(1 << index)
                    log.warning("VST %s reiniciado", bridge.plugin)
                    return
                except Exception as exc:
                    last = f"{type(exc).__name__}: {exc}"
                    fresh.close()
            log.error("VST %s no se pudo reiniciar: %s", bridge.plugin, last)
            if self.failure_callback:
                self.failure_callback(os.path.basename(bridge.plugin) + " (" + str(last)[:200] + ")")
        threading.Thread(target=work, daemon=True).start()

    def has_active(self):
        with self._lock:
            return any(not b.failed for b in self._bridges)

    def active_bridges(self):
        with self._lock:
            return list(self._bridges)

    def apply_parameters(self, saved, programs=None):
        """Aplica preset y valores guardados ({ruta del plugin: ...}) a los puentes activos."""
        for bridge in self.active_bridges():
            if not getattr(bridge, "params_supported", False):
                continue
            if programs:
                program = programs.get(bridge.plugin)
                if program is not None:
                    try:
                        bridge.set_program(int(program))
                    except Exception as exc:
                        logging.getLogger(__name__).warning("VST %s: no se pudo aplicar el preset %s: %s", bridge.plugin, program, exc)
            values = saved.get(bridge.plugin)
            if not values:
                continue
            for index, value in values.items():
                try:
                    bridge.set_parameter(int(index), float(value))
                except Exception as exc:
                    logging.getLogger(__name__).warning("VST %s: no se pudo aplicar el parámetro %s: %s", bridge.plugin, index, exc)

    def _rebuild_native(self):
        """Refleja la tupla de puentes en la cadena nativa. Si alguno no tiene
        puente nativo, la cadena queda vacía y process() usa el camino Python."""
        nc = self._nchain
        if nc is None:
            return
        native_vst.chain_clear(nc)
        with self._lock:
            bridges = self._bridges
        for bridge in bridges:
            nb = getattr(bridge, "_nb", None)
            if nb is None:
                native_vst.chain_clear(nc)
                return
            native_vst.chain_add(nc, nb)
        self._ngains = None
        self._nseen_failed = 0

    def process(self, audio):
        with self._lock:
            bridges = self._bridges
        if self._nchain is not None and bridges and all(
                getattr(b, "_nb", None) is not None for b in bridges):
            # Camino nativo: cadena completa en C++ (ganancias, puentes, techo).
            block = np.array(audio, dtype=np.float32, order="C")  # copia: el C++ edita en el sitio
            if block.ndim != 2 or block.shape[1] != 2 or not 0 < len(block) <= 8192:
                return audio
            gains = (self.input_db, self.output_db, self.protect_peaks)
            if gains != self._ngains:
                native_vst.chain_set_gains(self._nchain, *gains)
                self._ngains = gains
            processed = native_vst.chain_process(self._nchain, block)
            if processed:
                in_peak, out_peak, _, _ = native_vst.chain_peaks(self._nchain)
                self._measure(in_peak, out_peak)
            mask = native_vst.chain_failed_mask(self._nchain)
            new = mask & ~self._nseen_failed
            self._nseen_failed = mask
            for i, bridge in enumerate(bridges):
                if new & (1 << i):
                    self._restart_async(bridge)
            return block
        if not any(not b.failed for b in bridges):
            return audio
        original = audio
        audio = scale_audio(audio, 10 ** (self.input_db / 20))
        input_peak = peak_level(audio)
        for bridge in bridges:
            if not bridge.failed:
                audio = bridge.process_block(audio)
                if bridge.failed:
                    self._restart_async(bridge)
        if not any(not b.failed for b in bridges):
            return original
        output, peak = vst_output(audio, 10 ** (self.output_db / 20),
                                  self.protect_peaks, 10 ** (-1.0 / 20))
        self._measure(input_peak, peak)
        return output

    def close(self):
        nc, self._nchain = self._nchain, None
        if nc is not None:
            native_vst.destroy_chain(nc)  # no toca los puentes: se cierran abajo
        with self._lock:
            old, self._bridges = self._bridges, ()
        for bridge in old:
            bridge.close()
