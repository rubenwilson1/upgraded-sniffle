"""Cliente de transporte para un host VST externo. No carga DLL en el proceso de emisión."""
import os
import struct
import subprocess
import threading
import queue
import numpy as np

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
        self.failed = False
        self.last_error = ""
        self.lock = threading.Lock()

    def start(self):
        if self.process is not None:
            raise RuntimeError("Puente ya iniciado")
        self.process = subprocess.Popen(
            [self.executable, self.plugin, str(self.rate)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, bufsize=0,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        threading.Thread(target=self._worker, daemon=True).start()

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
            while not self.failed:
                block = self.requests.get()
                if block is None:
                    return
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
                self.responses.put_nowait(result)
        except Exception as exc:
            self.last_error = str(exc)
            self.failed = True
            try:
                self.responses.put_nowait(None)
            except queue.Full:
                pass

    def process_block(self, audio):
        """Bypass ante error. Llamar desde trabajador DSP, no callback de dispositivo."""
        if self.failed:
            return audio
        if self.process is None or self.process.poll() is not None:
            self.last_error = "El proceso del puente no está activo"
            self.close()
            return audio
        block = np.ascontiguousarray(audio, dtype="<f4")
        if block.ndim != 2 or block.shape[1] != 2 or not 0 < len(block) <= MAX_FRAMES:
            return audio
        if not self.lock.acquire(blocking=False):
            return audio
        try:
            self.requests.put_nowait(block)
            result = self.responses.get(timeout=self.timeout)
            if result is None:
                self.close()
                return audio
            return result
        except (queue.Empty, queue.Full):
            self.last_error = "Tiempo de espera agotado o cola VST ocupada"
            self.close()
            return audio
        finally:
            self.lock.release()

    def close(self):
        self.failed = True
        try:
            self.requests.put_nowait(None)
        except queue.Full:
            pass
        if self.process is not None:
            try:
                self.process.kill()
            except OSError:
                pass

def bridge_path(base, bits):
    if bits not in (32, 64):
        raise ValueError("Arquitectura no compatible")
    return os.path.join(base, "VSTBridge%d.exe" % bits)
