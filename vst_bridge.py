"""Cliente de transporte para un host VST externo. No carga DLL en el proceso de emisión."""
import logging
import sys
import os
import struct
import subprocess
import threading
import queue
import logging
import numpy as np
from native_mixer import vst_pipe_exchange
import native_vst

HEADER = struct.Struct("<4sII")
MAX_FRAMES = 8192

class VSTBridge:
    def __init__(self, executable, plugin, rate=44100, timeout=0.1):
        self.executable = executable
        self.plugin = plugin
        self.rate = rate
        self.timeout = timeout
        self.process = None
        self.requests = queue.Queue(maxsize=1)
        self.responses = queue.Queue(maxsize=1)
        self._failed = False
        self._nb = None  # puente nativo (hilo trabajador y colas en C++); None = camino Python
        self.last_error = ""
        self.lock = threading.Lock()
        self.pending = False
        self.missed = 0
        self.stderr_tail = []
        self.last_detail = ""
        self.params_supported = False

    @property
    def failed(self):
        if self._failed:
            return True
        nb = self._nb
        return nb is not None and native_vst.bridge_failed(nb)

    @failed.setter
    def failed(self, value):
        self._failed = bool(value)

    def start(self):
        if self.process is not None:
            raise RuntimeError("Puente ya iniciado")
        self.process = subprocess.Popen(
            [self.executable, self.plugin, str(self.rate)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, bufsize=0,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self._nb = native_vst.open_bridge(self.process)
        if self._nb is None:
            threading.Thread(target=self._worker, daemon=True).start()
        threading.Thread(target=self._read_stderr, daemon=True).start()

    def _read_stderr(self):
        try:
            for line in iter(self.process.stderr.readline, b""):
                text = line.decode("utf-8", errors="replace").strip()
                self.stderr_tail.append(text)
                del self.stderr_tail[:-20]
                if text.startswith("SRBVST "):
                    try:
                        self.params_supported = int(text.split()[1]) >= 2
                    except (ValueError, IndexError):
                        pass
        except (OSError, ValueError):
            pass

    @staticmethod
    def _read_exact(pipe, size):
        result = bytearray()
        while len(result) < size:
            block = pipe.read(size-len(result))
            if not block:
                raise EOFError("Puente desconectado")
            result.extend(block)
        return result

    def _worker(self):
        try:
            with vst_pipe_exchange(self.process) as exchange:
                while not self.failed:
                    item = self.requests.get()
                    if item is None:
                        return
                    if isinstance(item, (bytes, bytearray)):
                        result = self._exchange_param_bytes(item)
                    else:
                        result = exchange(item) if exchange is not None else self._exchange_python(item)
                    self.responses.put_nowait(result)
        except Exception as exc:
            logging.getLogger(__name__).error("Error interno: %s en línea %s", sys.exc_info()[0].__name__, sys.exc_info()[2].tb_lineno if sys.exc_info()[2] else "?")
            self.last_error = f"{type(exc).__name__}: {exc}"
            self.failed = True
            try:
                self.responses.put_nowait(None)
            except queue.Full:
                pass

    def _exchange_python(self, block):
        payload = HEADER.pack(b"VST1", len(block), 2) + block.tobytes()
        view = memoryview(payload)
        while view:
            n = self.process.stdin.write(view)
            if not n:
                raise EOFError("Puente desconectado")
            view = view[n:]
        magic, frames, channels = HEADER.unpack(self._read_exact(self.process.stdout, HEADER.size))
        if magic != b"VST1" or frames != len(block) or channels != 2:
            raise ValueError("Respuesta VST inválida")
        data = self._read_exact(self.process.stdout, frames*channels*4)
        result = np.frombuffer(data, dtype="<f4").reshape(frames, channels).copy()
        if not np.isfinite(result).all():
            raise ValueError("Audio VST inválido")
        return result

    def _exchange_param_bytes(self, payload):
        """Petición de parámetros (magia VPR1) por las mismas tuberías, solo desde el trabajador."""
        view = memoryview(payload)
        while view:
            n = self.process.stdin.write(view)
            if not n:
                raise EOFError("Puente desconectado")
            view = view[n:]
        magic, length, status = HEADER.unpack(self._read_exact(self.process.stdout, HEADER.size))
        if magic != b"VPR1" or length > 4*1024*1024:
            raise ValueError("Respuesta de parámetros VST inválida")
        return (status, self._read_exact(self.process.stdout, length))

    def _param_call(self, cmd, index=0, value=None, timeout=10.0):
        """Envía una petición de parámetros y espera la respuesta. None si no hay soporte o falla."""
        if not self.params_supported:
            return None
        if self.failed or self.process is None or self.process.poll() is not None:
            return None
        if self._nb is not None:
            result = native_vst.bridge_param(self._nb, cmd, index,
                                             value if value is not None else 0.0, timeout)
            if result is None:
                return None
            status, data = result
            return data if status == 0 else None
        payload = HEADER.pack(b"VPR1", cmd, index) + (struct.pack("<f", float(value)) if cmd == 2 else b"")
        with self.lock:
            if self.pending:
                try:
                    stale = self.responses.get_nowait()
                except queue.Empty:
                    return None
                self.pending = False
                if stale is None:
                    return None
            try:
                self.requests.put_nowait(payload)
            except queue.Full:
                return None
            self.pending = True
            try:
                result = self.responses.get(timeout=timeout)
            except queue.Empty:
                self.pending = False
                return None
            self.pending = False
            if result is None:
                return None
            status, data = result
            return data if status == 0 else None

    @staticmethod
    def _decode_entries(data):
        entries = []
        off = 0
        while off + 8 <= len(data):
            index, value = struct.unpack_from("<If", data, off)
            off += 8
            texts = []
            for _ in range(3):
                if off + 2 > len(data):
                    return entries
                (n,) = struct.unpack_from("<H", data, off)
                off += 2
                texts.append(data[off:off+n].decode("utf-8", errors="replace"))
                off += n
            entries.append({"index": index, "value": value, "name": texts[0], "display": texts[1], "label": texts[2]})
        return entries

    def list_parameters(self, timeout=10.0):
        """Lista de parámetros del plugin, o None si el puente no los admite."""
        body = self._param_call(0, timeout=timeout)
        if body is None or len(body) < 4:
            return None
        (count,) = struct.unpack_from("<I", body, 0)
        return self._decode_entries(body[4:])[:count]

    def get_parameter(self, index, timeout=10.0):
        body = self._param_call(1, index, timeout=timeout)
        entries = self._decode_entries(body) if body else []
        return entries[0] if entries else None

    def set_parameter(self, index, value, timeout=10.0):
        """Fija un parámetro (valor normalizado 0..1) y devuelve su estado, o None si falla."""
        body = self._param_call(2, index, value, timeout=timeout)
        entries = self._decode_entries(body) if body else []
        return entries[0] if entries else None

    def list_programs(self, timeout=10.0):
        """Presets del plugin: {count, current, names}, o None si el puente no los admite."""
        body = self._param_call(3, timeout=timeout)
        if body is None or len(body) < 8:
            return None
        count, current = struct.unpack_from("<Ii", body, 0)
        off = 8
        names = []
        for _ in range(count):
            if off + 2 > len(body):
                break
            (n,) = struct.unpack_from("<H", body, off)
            off += 2
            names.append(body[off:off+n].decode("utf-8", errors="replace"))
            off += n
        return {"count": count, "current": current, "names": names}

    def set_program(self, index, timeout=10.0):
        """Cambia el preset activo y devuelve {index, name}, o None si falla."""
        body = self._param_call(4, index, timeout=timeout)
        if body is None or len(body) < 6:
            return None
        (current,) = struct.unpack_from("<i", body, 0)
        (n,) = struct.unpack_from("<H", body, 4)
        return {"index": current, "name": body[6:6+n].decode("utf-8", errors="replace")}

    def process_block(self, audio):
        """Bypass ante error. Llamar desde trabajador DSP, no callback de dispositivo."""
        if self.failed:
            return audio
        if self.process is None or self.process.poll() is not None:
            code = self.process.poll() if self.process is not None else None
            self.last_error = "El proceso del puente terminó" + (f" con código {code}" if code is not None else " sin iniciarse")
            self.close()
            return audio
        if self._nb is not None:
            # Camino nativo: el trabajador, las colas y el timeout viven en C++.
            # Copia propia: el C++ trabaja sobre el bloque en el sitio.
            block = np.array(audio, dtype="<f4", order="C")
            if block.ndim != 2 or block.shape[1] != 2 or not 0 < len(block) <= MAX_FRAMES:
                return audio
            if native_vst.bridge_process(self._nb, block, self.timeout):
                self.missed = 0
                return block
            self.missed = native_vst.bridge_missed(self._nb)
            if self.failed:
                detail = native_vst.bridge_last_error(self._nb)
                if detail:
                    self.last_error = detail
                self.close()
            return audio
        block = np.ascontiguousarray(audio, dtype="<f4")
        if block.ndim != 2 or block.shape[1] != 2 or not 0 < len(block) <= MAX_FRAMES:
            return audio
        if not self.lock.acquire(blocking=False):
            return audio
        try:
            if self.pending:
                try:
                    stale = self.responses.get_nowait()
                except queue.Empty:
                    self.missed += 1
                    if self.missed >= 100:
                        self.last_error = "Puente VST sin respuesta sostenida"
                        self.close()
                    return audio
                self.pending = False
                if stale is None:
                    self.close()
                    return audio
            self.requests.put_nowait(block)
            self.pending = True
            result = self.responses.get(timeout=self.timeout)
            self.pending = False
            if result is None:
                self.close()
                return audio
            self.missed = 0
            return result
        except queue.Empty:
            self.missed += 1
            if self.timeout >= 1 or self.missed >= 100:
                self.last_error = "Tiempo de espera VST agotado"
                self.close()
            return audio
        except queue.Full:
            return audio
        finally:
            self.lock.release()

    def close(self):
        self.failed = True
        if self.last_error:
            self.last_detail = self.last_error + ((" | " + " | ".join(self.stderr_tail[-3:])) if self.stderr_tail else "")
            logging.getLogger(__name__).warning("VST %s: %s; %s", self.plugin, self.last_error, " | ".join(self.stderr_tail))
        try:
            self.requests.put_nowait(None)
        except queue.Full:
            pass
        if self.process is not None:
            try:
                self.process.kill()
            except OSError:
                logging.getLogger(__name__).error("Error interno: %s en línea %s", sys.exc_info()[0].__name__, sys.exc_info()[2].tb_lineno if sys.exc_info()[2] else "?")
                pass
        nb, self._nb = self._nb, None
        if nb is not None:
            # Tras matar el host: el trabajador nativo sale de la E/S y se une.
            native_vst.close_bridge(nb)

def bridge_path(base, bits):
    if bits not in (32, 64):
        raise ValueError("Arquitectura no compatible")
    return os.path.join(base, "VSTBridge%d.exe" % bits)
