import logging
import sys
from PySide6.QtGui import QKeySequence
import time
import os
import random
import threading
import logging
import sys
import subprocess
import shutil


def _wait_for_pcm_entry(cancel, deadline, clock=time.monotonic):
    """Return True on cancellation, never release an active deck early."""
    while True:
        remaining = deadline - clock()
        if remaining <= 0:
            return cancel.is_set()
        # Windows can finish a timed wait before the monotonic deadline.
        # Recheck it without a busy loop, even for sub-millisecond remainders.
        if cancel.wait(max(.001, remaining)):
            return True


def _enter_audio_mmcss():
    if sys.platform != 'win32':
        return None
    try:
        import ctypes as c
        from ctypes import wintypes as w
        avrt = c.WinDLL('avrt', use_last_error=True)
        avrt.AvSetMmThreadCharacteristicsW.argtypes = [w.LPCWSTR, c.POINTER(w.DWORD)]
        avrt.AvSetMmThreadCharacteristicsW.restype = w.HANDLE
        avrt.AvRevertMmThreadCharacteristics.argtypes = [w.HANDLE]
        avrt.AvRevertMmThreadCharacteristics.restype = w.BOOL
        index = w.DWORD()
        handle = avrt.AvSetMmThreadCharacteristicsW('Audio', c.byref(index))
        return (avrt, handle) if handle else None
    except Exception:
        logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
        return None

import numpy as np
from silence_margin import silence_margin_ms, silence_margin_frames, silence_threshold_for
from fade_handoff import preferred_audible_anchor
from native_mixer import peak_level, audible_window, resample_track_into, resample_track_window, process_deck_audio, virtual_tone, time_pips, decode_pcm16le, NativeBlockingOutput, NativeTrackReader, NativeHipTrack, DeckTimeline, stop_ffmpeg
from audio_buffer import normalize_local_playback_buffer_ms
import media_probe_native
import native_audio_io
import sounddevice as sd

def _shared_audio_settings(device, kind):
    import sys
    if sys.platform != "win32":
        return None
    info = sd.query_devices(device, kind)
    host = sd.query_hostapis(info["hostapi"])["name"]
    return sd.WasapiSettings(exclusive=False, auto_convert=True) if "WASAPI" in host.upper() else None
import soundfile as sf

from PySide6.QtWidgets import QApplication, QListWidget, QListWidgetItem, QAbstractItemView
from PySide6.QtCore import Qt, QObject, Signal, QTimer

try:
    from accessibility_manager import accessibility
except ImportError:
    accessibility = None


RANDOM_PREFIX = "[ALEATORIA]"
AUDIO_EXTENSIONS = (".mp3", ".wav", ".ogg", ".flac", ".aac", ".m4a", ".alac", ".aiff", ".aif", ".wma", ".opus")


class _VirtualTrackError(Exception):
    """Salto interno: la pista es virtual y no se abre con SoundFile.
    Se captura en silencio unas lineas mas abajo; nunca llega al registro."""


STREAM_PREFIX = "stream+"
_stream_duration_hints = {}


def register_stream_duration(url: str, seconds: float):
    """Duración estimada de una URL en streaming (la usan los fundidos y el solape)."""
    if url and seconds and seconds > 0:
        _stream_duration_hints[url] = float(seconds)
        if len(_stream_duration_hints) > 64:
            _stream_duration_hints.pop(next(iter(_stream_duration_hints)))


class StreamingTrackReader:
    """PCM estéreo float32 decodificado al vuelo con ffmpeg desde una URL, sin disco.
    Lectura secuencial; los seeks no aplican (el deck los ignora con este lector)."""

    def __init__(self, url: str, samplerate: int):
        self._sr = int(samplerate)
        exe = find_ffmpeg()
        if not exe:
            raise RuntimeError("FFmpeg no disponible")
        self._proc = subprocess.Popen(
            [exe, "-nostdin", "-v", "error", "-rw_timeout", "15000000",
             "-i", resolve_remote_credentials(url), "-vn", "-ac", "2",
             "-ar", str(self._sr), "-c:a", "pcm_f32le", "-f", "f32le", "-"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self._buf = bytearray()
        self._eof = False
        self._frames_read = 0
        self._ffmpeg_errors = set()
        self._last_pcm_at = time.monotonic()
        self._eof_at = None
        self._stderr_worker = threading.Thread(target=self._classify_stderr,daemon=True)
        self._stderr_worker.start()

    def _classify_stderr(self):
        # Drain concurrently so FFmpeg cannot block writing diagnostics while
        # the deck waits for PCM. Keep fixed categories only: error lines can
        # contain complete signed URLs, login names or query strings.
        try:
            with self._proc.stderr as messages:
                while line := messages.readline(4096):
                    line = line.lower()
                    if b'timed out' in line or b'operation timeout' in line:
                        self._ffmpeg_errors.add('timeout')
                    if b'ends prematurely' in line or b'partial file' in line or b'unexpected offset' in line:
                        self._ffmpeg_errors.add('truncated')
                    if b'connection reset' in line or b'connection refused' in line:
                        self._ffmpeg_errors.add('connection')
                    if b'error during demuxing' in line or b'invalid data found' in line:
                        self._ffmpeg_errors.add('demux')
        except (OSError, ValueError):
            pass

    def report_end(self, *, expected=None, cancelled=False, deck=None, token=None):
        code = self._proc.poll()
        if self._eof and code is None:
            try:
                code = self._proc.wait(timeout=.12)
            except subprocess.TimeoutExpired:
                pass
        if self._eof and code is not None:
            self._stderr_worker.join(timeout=.05)
        observed = self._frames_read / self._sr
        short = expected is not None and expected - observed > max(1., min(5., .015*expected))
        categories = set(self._ffmpeg_errors)
        if cancelled:
            reason = 'detenido'
        elif 'timeout' in categories:
            reason = 'timeout de lectura'
        elif 'truncated' in categories:
            reason = 'respuesta truncada o rango rechazado'
        elif 'connection' in categories:
            reason = 'fallo de conexión'
        elif code not in (0,None) or 'demux' in categories:
            reason = 'error de FFmpeg sin causa concreta'
        elif self._eof and short:
            reason = 'fin prematuro sin causa informada'
        elif self._eof and expected is None:
            reason = 'fin sin duración prevista'
        elif self._eof:
            reason = 'fin compatible con la duración prevista'
        else:
            reason = 'límite de reproducción o lectura interrumpida'
        gap = None if self._eof_at is None else self._eof_at - self._last_pcm_at
        logging.getLogger('programme').warning(
            'Podcast RSS: fin del lector deck=%s token=%s motivo=%s PCM=%.3fs previsto=%s sin_PCM=%s FFmpeg=%s señales=%s',
            deck,token,reason,observed,'?' if expected is None else f'{expected:.3f}s',
            '?' if gap is None else f'{gap:.3f}s',code,','.join(sorted(categories)) or '-')
        return reason

    def _fill(self, want, cancelled=None):
        while len(self._buf) < want and not self._eof:
            if cancelled is not None and cancelled.is_set():
                return False
            chunk = self._proc.stdout.read1(min(65536, want - len(self._buf)))
            if not chunk:
                self._eof = True
                self._eof_at = time.monotonic()
                break
            self._last_pcm_at = time.monotonic()
            self._buf.extend(chunk)
        return True

    def prime(self, frames):
        self._fill(int(frames) * 8)
        if len(self._buf) < 8:
            raise RuntimeError('El episodio RSS no entregó audio')

    def read(self, frames: int, *, reserve=0, cancelled=None):
        # Until EOF, retain the requested tail so its last samples can fade.
        if not self._fill((int(frames) + int(reserve)) * 8, cancelled):
            return np.zeros((0, 2), dtype=np.float32)
        n = min(len(self._buf) // 8, int(frames))
        if n <= 0:
            return np.zeros((0, 2), dtype=np.float32)
        raw = bytes(self._buf[:n * 8])
        del self._buf[:n * 8]
        self._frames_read += n
        return np.frombuffer(raw, dtype=np.float32).reshape(-1, 2).copy()

    def remaining_if_eof(self):
        return len(self._buf) // 8 if self._eof else None

    def stop(self):
        try:
            stop_ffmpeg(self._proc)
        finally:
            self._proc.stdout.close()


class PrimedPodcast:
    """Transfer a ready decoder from the feed worker to exactly one deck."""
    def __init__(self, url, rate, seconds):
        self.reader = StreamingTrackReader(url, rate)
        self.rate = rate
        try:
            self.reader.prime(1024 + round(min(30, seconds) * rate))
        except Exception:
            self.reader.report_end()
            self.reader.stop()
            self.reader = None
            raise

    def ready_for_rate(self, rate):
        return self.rate == rate and self.reader is not None

    def take(self, rate):
        if not self.ready_for_rate(rate):
            return None
        reader, self.reader = self.reader, None
        return reader

    def __del__(self):
        # An expired/cancelled event should not block the GUI on FFmpeg cleanup.
        reader = getattr(self, 'reader', None)
        if reader is not None:
            try:
                threading.Thread(target=reader.stop, daemon=True).start()
            except RuntimeError:
                pass


def resample_stereo(audio: np.ndarray, src_sr: int, dst_sr: int) -> np.ndarray:
    """Re-muestreo lineal rápido y seguro para bloques estéreo float32."""
    if audio is None or len(audio) == 0 or src_sr == dst_sr or src_sr <= 0 or dst_sr <= 0:
        return audio
    num_samples = max(1, int(round(len(audio) * float(dst_sr) / float(src_sr))))
    if num_samples == len(audio):
        return audio
    out = np.empty((num_samples, audio.shape[1]), dtype=np.float32)
    if len(audio) == 1:
        out[:] = audio[0]
        return out
    # Limit temporary interpolation arrays even for multi-hour recordings.
    scale = (len(audio) - 1) / max(1, num_samples - 1)
    if resample_track_into(out, audio, scale):
        return out
    for start in range(0, num_samples, 65536):
        end = min(start + 65536, num_samples)
        positions = np.arange(start, end, dtype=np.float64) * scale
        left = np.minimum(positions.astype(np.int64), len(audio) - 1)
        right = np.minimum(left + 1, len(audio) - 1)
        fraction = (positions - left).astype(np.float32)[:, None]
        out[start:end] = audio[left] + (audio[right] - audio[left]) * fraction
    return out


def ensure_stereo_float32(audio_data) -> np.ndarray:
    """Garantiza array contiguo float32 con forma (N, 2)."""
    data = np.ascontiguousarray(audio_data, dtype=np.float32)
    if data.ndim == 1:
        data = np.column_stack((data, data))
    elif data.ndim == 2 and data.shape[1] == 1:
        data = np.column_stack((data[:, 0], data[:, 0]))
    elif data.ndim == 2 and data.shape[1] > 2:
        data = np.ascontiguousarray(data[:, :2], dtype=np.float32)
    return data



class _ContinuousMp3Reader:
    """Read consecutive MP3 blocks without SoundFile's post-read seek."""

    def __init__(self, source):
        self.source = source
        self._handle = source._file
        self._position = source.tell()

    def __getattr__(self, name):
        return getattr(self.source, name)

    def tell(self):
        return self._position

    def seek(self, frame):
        value = sf._snd.sf_seek(self._handle, int(frame), 0)
        if value < 0:
            raise RuntimeError('No se pudo buscar la muestra del MP3')
        self._position = value
        return value

    def read(self, frames, *, dtype, always_2d):
        assert dtype == 'float32' and always_2d
        out = np.empty((frames, self.channels), dtype=np.float32)
        pointer = sf._ffi.cast('float *', out.ctypes.data)
        count = sf._snd.sf_readf_float(self._handle, pointer, frames)
        if count < 0 or sf._snd.sf_error(self._handle):
            raise RuntimeError('Lectura incompleta del MP3')
        self._position += count
        return out[:count]


def seek_audio_boundary(source, frame, mp3_trim_preroll=False):
    if mp3_trim_preroll and 0 < frame <= round(source.samplerate * 2.11):
        # Some MP3 decoders return warm-up zeros after a direct seek to an
        # arbitrary frame. Decode a bounded prefix to build codec history.
        source.seek(0)
        source.read(frame, dtype="float32", always_2d=True)
    elif source.tell() != frame:
        source.seek(frame)

class _StreamingResampler:
    """Sequential bounded-memory interpolation over a trimmed SoundFile."""
    def __init__(self, source, first, last, target_rate, *, mp3_trim_preroll=False):
        self.source = source
        self.first = first
        self.mp3_trim_preroll = mp3_trim_preroll
        self.frames = last - first
        self.total = max(1, round(self.frames * target_rate / source.samplerate))
        self.scale = (self.frames - 1) / max(1, self.total - 1)
        self.start = 0
        self.cache = np.empty((0, 2), dtype=np.float32)

    def read(self, pos, count):
        if count <= 0:
            return np.empty((0, 2), dtype=np.float32)
        last_source_frame = self.frames - 1
        lo = min(int(pos * self.scale), last_source_frame)
        hi = min(int((pos + count - 1) * self.scale) + 1, last_source_frame) + 1
        if lo < self.start or hi > self.start + len(self.cache):
            end = self.start + len(self.cache)
            requested = min(self.frames - lo, max(16384, hi - lo))
            if (self.mp3_trim_preroll and self.start <= lo < end
                    and self.source.tell() == self.first + end):
                # Keep the one interpolation sample overlapping the prior read.
                # Re-seeking an MP3 discards decoder state even in mid-song.
                old = self.cache[lo-self.start:]
                rest = self.source.read(requested - len(old), dtype="float32", always_2d=True)
                self.cache = np.concatenate((old, ensure_stereo_float32(rest)))
            else:
                seek_audio_boundary(self.source, self.first + lo, self.mp3_trim_preroll)
                self.cache = ensure_stereo_float32(self.source.read(requested, dtype="float32", always_2d=True))
            self.start = lo
        if hi > self.start + len(self.cache):
            raise RuntimeError("Lectura incompleta durante el remuestreo")
        native = resample_track_window(self.cache, pos, count, self.scale, self.start, self.frames)
        if native is not None:
            return native
        positions = np.arange(pos, pos + count, dtype=np.float64) * self.scale
        left = np.minimum(positions.astype(np.int64), last_source_frame)
        right = np.minimum(left + 1, last_source_frame)
        a = self.cache[left - self.start]
        b = self.cache[right - self.start]
        fraction = (positions - left).astype(np.float32)[:, None]
        return a + (b - a) * fraction


def is_random_track_entry(track_path: str) -> bool:
    """Determina si una entrada corresponde a pista aleatoria (.rot o carpeta aleatoria)."""
    if not track_path:
        return False
    if track_path.lower().startswith(("http://", "https://", "ftp://", "ftps://")):
        from urllib.parse import urlsplit, unquote
        try:
            parsed = urlsplit(track_path)
            return unquote(parsed.path.rstrip("/").rsplit("/", 1)[-1]) or parsed.hostname or "Archivo remoto"
        except ValueError:
            return "Archivo remoto"
    if track_path.startswith(RANDOM_PREFIX):
        return True
    if track_path.lower().endswith(".rot"):
        return True
    if os.path.isdir(track_path):
        return True
    return False


def split_url_credentials(url):
    """Separa usuario y contraseña de una URL http(s) de forma tolerante.

    Acepta '@', ':', '/', '?' y '#' sin codificar dentro de la contraseña (la
    dirección real empieza tras la última '@' válida) y también partes ya
    codificadas con %XX. Devuelve (url_limpia, usuario, contraseña) o
    (url, None, None) si no hay credenciales."""
    import re
    from urllib.parse import unquote
    m = re.match(r"^(https?://)(.+)$", url or "", re.IGNORECASE | re.DOTALL)
    if not m or "@" not in m.group(2):
        return url, None, None
    scheme, rest = m.group(1), m.group(2)
    first = re.match(r"^[^/@?#:]+(:\d+)?[/?#]", rest)
    if first and first.end() <= rest.index("@"):
        return url, None, None  # la '@' pertenece a la ruta o a la consulta
    host_re = re.compile(r"^(\[[0-9A-Fa-f:.]+\]|[^/@?#:\s]+)(:\d*)?([/?#].*)?$", re.DOTALL)
    for pos in range(len(rest) - 1, -1, -1):
        if rest[pos] != "@":
            continue
        tail = rest[pos + 1:]
        if not host_re.match(tail):
            continue
        userinfo = rest[:pos]
        user, sep, password = userinfo.partition(":")
        return scheme + tail, unquote(user), unquote(password) if sep else ""
    return url, None, None


def encode_url_credentials(url):
    """URL lista para ffmpeg: usuario y contraseña codificados con %XX."""
    from urllib.parse import quote
    clean, user, password = split_url_credentials(url)
    if user is None:
        return url
    scheme, rest = clean.split("://", 1)
    return scheme + "://" + quote(user, safe="") + ":" + quote(password, safe="") + "@" + rest


def store_remote_credentials(url):
    import hashlib
    import json
    clean, user, password = split_url_credentials(url)
    if user is None:
        return url
    import keyring
    account = hashlib.sha256(clean.encode("utf-8")).hexdigest()
    keyring.set_password("Servicios Radio Broadcaster", account, json.dumps([user, password]))
    return clean


def resolve_remote_credentials(url):
    from urllib.parse import quote
    import hashlib
    import json
    if split_url_credentials(url)[1] is not None:
        return encode_url_credentials(url)
    try:
        import keyring
        secret = keyring.get_password("Servicios Radio Broadcaster",
                                     hashlib.sha256(url.encode("utf-8")).hexdigest())
    except Exception:
        return url
    if not secret:
        return url
    user, password = json.loads(secret)
    scheme, rest = url.split("://", 1) if "://" in url else ("http", url)
    return scheme + "://" + quote(user, safe="") + ":" + quote(password, safe="") + "@" + rest


def format_track_display(track_path: str) -> str:
    """Devuelve solo el nombre del archivo o carpeta (sin ruta) o estado limpio."""
    if not track_path or track_path == "Detenido":
        return "Detenido"
    if track_path.startswith(RANDOM_PREFIX):
        folder = track_path[len(RANDOM_PREFIX):].strip()
        folder_name = os.path.basename(os.path.normpath(folder)) or folder
        return folder_name
    if track_path.startswith("[") and track_path.endswith("]"):
        return track_path
    return os.path.basename(os.path.normpath(track_path)) or track_path


def format_duration(seconds: float) -> str:
    if seconds is None or seconds <= 0:
        return "00:00"
    total = int(round(seconds))
    hours, rem = divmod(total, 3600)
    mins, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours:02d}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}"


_preload_lock = threading.Lock()
_preload_cache = None
_preload_busy = False
_preload_generation = 0


def _expire_preload(generation):
    global _preload_cache
    with _preload_lock:
        if generation == _preload_generation:
            _preload_cache = None


def preload_audio_file(path, max_mb=16):
    max_bytes = max(1, int(max_mb)) * 1024 * 1024
    global _preload_busy, _preload_cache, _preload_generation
    try:
        stat = os.stat(path)
        key = (os.path.abspath(path), stat.st_mtime_ns, stat.st_size)
    except OSError:
        logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
        return
    with _preload_lock:
        if _preload_cache and (_preload_cache[0] != key or _preload_cache[1].nbytes > max_bytes):
            _preload_cache = None
            _preload_generation += 1
        if _preload_busy or _preload_cache:
            return
        _preload_busy = True
    def worker():
        global _preload_busy, _preload_cache, _preload_generation
        try:
            if stat.st_size > min(20 * 1024 * 1024, max_bytes):
                return
            with sf.SoundFile(path) as source:
                if source.frames * source.channels * 4 > max_bytes:
                    return
                data = source.read(min(source.frames, max_bytes // (4 * source.channels)), dtype='float32')
                rate = source.samplerate
            if data.nbytes <= max_bytes:
                with _preload_lock:
                    _preload_cache = (key, data, rate)
                    _preload_generation += 1
                    generation = _preload_generation
                # Retain the bounded single-file cache until consumed or replaced.
        except Exception:
            logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
            pass
        finally:
            with _preload_lock:
                _preload_busy = False
    threading.Thread(target=worker, daemon=True).start()


def find_ffmpeg():
    roots = (getattr(sys, "_MEIPASS", ""), os.path.dirname(os.path.abspath(__file__)),
             os.path.dirname(sys.executable),
             os.path.join(os.path.dirname(sys.executable), "..", "Frameworks"),
             os.path.join(os.path.dirname(sys.executable), "..", "Resources"))
    for root in roots:
        if root:
            for name in ("ffmpeg", "ffmpeg.exe"):
                for folder in (root, os.path.join(root, "bin")):
                    candidate = os.path.abspath(os.path.join(folder, name))
                    if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
                        return candidate
    return shutil.which("ffmpeg") or shutil.which("ffmpeg.exe")


def virtual_spec(path):
    import json
    if path.startswith("[SILENCIO: ") and path.endswith("]"):
        duration = int(path[11:-1])
        if not 1 <= duration <= 86400:
            raise ValueError("Silencio inválido")
        return {"kind":"silence","duration":duration,"zero":True}
    if path.startswith("[SRB-PIPS:") and path.endswith("]"):
        spec = json.loads(path[10:-1])
        freq, ms, volume = float(spec.get("freq", 1000)), float(spec.get("duration", 100)), float(spec.get("volume", 100))
        if not 20 <= freq <= 20000 or not 10 <= ms <= 190 or not 0 <= volume <= 100:
            raise ValueError("Tono horario inválido")
        return {"kind": "PIPS", "freq": freq, "ms": ms, "volume": volume, "zero": True, "freqs": []}
    if not path.startswith("[SRB-TONE:") or not path.endswith("]"):
        return None
    spec = json.loads(path[10:-1])
    kind = spec["kind"]
    duration, pause, volume = (float(spec[k]) for k in ("duration","pause","volume"))
    if kind not in ("MF","DTMF") or not .001 <= duration <= 60 or not 0 <= pause <= 60 or not 0 <= volume <= 100:
        raise ValueError("Tono inválido")
    seq = str(spec["sequence"]).upper()
    keys = seq.split(";") if kind == "MF" else list(seq)
    if not keys or len(keys)>128:
        raise ValueError("Secuencia inválida")
    if kind == "MF":
        freqs = [(float(k.strip().replace(",",".")),) for k in keys]
        if any(not 5 <= f[0] <= 100 for f in freqs):
            raise ValueError("Frecuencia inválida")
    else:
        grid = ("123A","456B","789C","*0#D")
        mapping = {k:(r,c) for r,row in zip((697,770,852,941),grid) for c,k in zip((1209,1336,1477,1633),row)}
        freqs = [mapping[k] for k in keys]
    return dict(spec, duration=duration, pause=pause, volume=volume, freqs=freqs)


class VirtualAudio:
    def __init__(self, spec, rate):
        self.spec, self.rate = spec, rate
        if spec.get("kind") == "PIPS":
            self.short = round(spec["ms"] / 1000 * rate)
            self.long = self.short * 5
            self.period = round(rate)
            self.tone = self.short
            self.pause = 0
            self.freqs = []
            self.total = 5 * self.period + self.long
            return
        self.tone = round(spec["duration"]*rate)
        self.pause = round(spec.get("pause",0)*rate)
        self.freqs = spec.get("freqs",[])
        self.total = self.tone if not self.freqs else len(self.freqs)*self.tone+(len(self.freqs)-1)*self.pause

    def read(self, pos, count):
        count = min(count,self.total-pos)
        if self.spec.get("kind") == "PIPS":
            ramp = max(1, min(self.short // 2, round(self.rate * .005)))
            native = time_pips(pos, count, self.spec["freq"], self.short, self.long, self.period,
                               self.rate, self.spec["volume"], ramp)
            if native is not None:
                return native
            idx = np.arange(pos, pos + count)
            seg, off = np.divmod(idx, self.period)
            length = np.where(seg < 5, self.short, self.long)
            mask = (seg <= 5) & (off < length)
            vals = np.sin(2 * np.pi * self.spec["freq"] * off / self.rate)
            env = np.clip(np.minimum(off, length - 1 - off) / ramp, 0, 1)
            out = np.where(mask, vals * env * self.spec["volume"] / 100, 0).astype(np.float32)
            return np.repeat(out[:, None], 2, axis=1)
        ramp = 0 if self.spec.get("zero",True) else max(1,min(self.tone//2,round(self.rate*.01)))
        native = virtual_tone(pos, count, self.tone, self.pause, self.freqs,
                              self.rate, self.spec.get("volume", 0), ramp)
        if native is not None:
            return native
        out = np.zeros(count,dtype=np.float32)
        if self.freqs:
            idx = np.arange(pos,pos+count)
            segment, offset = np.divmod(idx,self.tone+self.pause)
            for k in np.unique(segment):
                mask = (segment==k)&(offset<self.tone)
                t = offset[mask]/self.rate
                freqs = self.freqs[k]
                values = sum(np.sin(2*np.pi*f*t) for f in freqs)/len(freqs)
                if not self.spec.get("zero",True):
                    n = max(1,min(self.tone//2,round(self.rate*.01)))
                    values *= np.clip(np.minimum(offset[mask],self.tone-1-offset[mask])/n,0,1)
                out[mask] = values*self.spec["volume"]/100
        return np.repeat(out[:,None],2,axis=1)


def read_audio_file(file_path):
    """Use cached audio, libsndfile, then optional LAME HIP."""
    spec = virtual_spec(file_path)
    if spec is not None:
        source = VirtualAudio(spec, 44100)
        if source.total > 44100*300:
            raise ValueError("Use reproducción por bloques para pistas virtuales largas")
        return source.read(0,source.total),44100
    if file_path.lower().startswith(("http://", "https://", "ftp://", "ftps://")):
        exe = find_ffmpeg()
        if not exe:
            raise RuntimeError("FFmpeg no disponible para archivos remotos")
        try:
            result = subprocess.run([exe, "-nostdin", "-v", "error", "-rw_timeout", "15000000",
                                     "-i", resolve_remote_credentials(file_path), "-vn", "-ac", "2", "-ar", "44100",
                                     "-f", "f32le", "pipe:1"],
                                    capture_output=True, check=True, timeout=120,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (subprocess.SubprocessError, OSError):
            raise RuntimeError("No se pudo descargar o decodificar el archivo remoto") from None
        data = np.frombuffer(result.stdout, dtype="<f4").reshape(-1, 2)
        if not len(data):
            raise RuntimeError("Archivo remoto sin audio")
        return data, 44100
    global _preload_cache
    try:
        key = (os.path.abspath(file_path), os.stat(file_path).st_mtime_ns, os.path.getsize(file_path))
        with _preload_lock:
            if _preload_cache and _preload_cache[0] == key:
                _, data, rate = _preload_cache
                _preload_cache = None
                return data, rate
    except OSError:
        logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
        pass
    try:
        return sf.read(file_path, dtype='float32')
    except Exception as original:
        logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
        if not os.path.isfile(file_path):
            raise
        errors = [str(original)]
        if file_path.lower().endswith(".mp3"):
            try:
                return _decode_mp3_lame(file_path)
            except Exception as fallback:
                logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
                errors.append(str(fallback))
        try:
            exe = find_ffmpeg()
            if not exe:
                raise RuntimeError("FFmpeg no disponible")
            result = subprocess.run([exe, "-nostdin", "-v", "error", "-i", file_path,
                                     "-vn", "-ac", "2", "-ar", "44100", "-f", "f32le", "pipe:1"],
                                    capture_output=True, check=True, timeout=120,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            data = np.frombuffer(result.stdout, dtype="<f4").reshape(-1, 2)
            if not len(data):
                raise RuntimeError("Archivo sin audio")
            return data, 44100
        except Exception as fallback:
            logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
            raise RuntimeError("; ".join(errors + [str(fallback)])) from fallback


def _decode_mp3_lame(file_path):
    import ctypes as c
    import ctypes.util
    import sys

    class MP3Data(c.Structure):
        _fields_ = [(name, c.c_int) for name in
                    ("header_parsed", "stereo", "samplerate", "bitrate",
                     "mode", "mode_ext", "framesize")] + [
                    ("nsamp", c.c_ulong), ("totalframes", c.c_int),
                    ("framenum", c.c_int)]

    names = ("libmp3lame.dll", "lame_enc.dll", "libmp3lame-0.dll",
             "libmp3lame.so.0", "libmp3lame.dylib")
    roots = (os.path.dirname(os.path.abspath(__file__)),
             getattr(sys, "_MEIPASS", ""), os.path.dirname(sys.executable))
    candidates = [os.path.join(root, name) for root in roots if root
                  for name in names if os.path.isfile(os.path.join(root, name))]
    system_lib = ctypes.util.find_library("mp3lame")
    if system_lib:
        candidates.append(system_lib)
    lib = None
    for candidate in candidates:
        try:
            trial = c.CDLL(candidate)
            trial.hip_decode_init
            trial.hip_decode1_headers
            trial.hip_decode_exit
            lib = trial
            break
        except (OSError, AttributeError):
            continue
    if lib is None:
        raise RuntimeError("No se encuentra una biblioteca LAME con HIP compatible")
    native = NativeHipTrack.open(lib)
    if native is not None:
        with open(file_path, "rb") as source:
            return native.decode(source)
    lib.hip_decode_init.argtypes = []
    lib.hip_decode_init.restype = c.c_void_p
    lib.hip_decode_exit.argtypes = [c.c_void_p]
    lib.hip_decode_exit.restype = c.c_int
    lib.hip_decode1_headers.argtypes = [
        c.c_void_p, c.POINTER(c.c_ubyte), c.c_size_t,
        c.POINTER(c.c_short), c.POINTER(c.c_short), c.POINTER(MP3Data)]
    lib.hip_decode1_headers.restype = c.c_int
    hip = lib.hip_decode_init()
    if not hip:
        raise RuntimeError("No se pudo inicializar HIP")
    left = (c.c_short * 1152)()
    right = (c.c_short * 1152)()
    info = MP3Data()
    blocks = []
    rate = 0
    channels = 0
    try:
        def feed(raw):
            nonlocal rate, channels
            buf = (c.c_ubyte * max(1, len(raw)))()
            if raw:
                c.memmove(buf, raw, len(raw))
            size = len(raw)
            while True:
                n = lib.hip_decode1_headers(hip, buf, size, left, right, c.byref(info))
                size = 0
                if n < 0 or n > 1152:
                    raise RuntimeError("Error de decodificación HIP")
                if n == 0:
                    break
                if info.samplerate <= 0 or info.stereo not in (1, 2):
                    raise RuntimeError("Cabecera MP3 no válida")
                if rate and (rate != info.samplerate or channels != info.stereo):
                    raise RuntimeError("El MP3 cambia de formato durante la reproducción")
                rate, channels = info.samplerate, info.stereo
                block = np.empty((n, 2), dtype=np.float32)
                left_pcm = decode_pcm16le(np.ctypeslib.as_array(left)[:n].astype("<i2", copy=False))
                block[:, 0] = left_pcm
                block[:, 1] = (decode_pcm16le(np.ctypeslib.as_array(right)[:n].astype("<i2", copy=False))
                               if channels == 2 else left_pcm)
                blocks.append(block)

        with open(file_path, "rb") as source:
            header = source.read(10)
            if len(header) == 10 and header[:3] == b"ID3" and all(x < 128 for x in header[6:10]):
                tag_size = 0
                for byte in header[6:10]:
                    tag_size = (tag_size << 7) | byte
                source.seek(10 + tag_size + (10 if header[3] == 4 and header[5] & 16 else 0))
            else:
                source.seek(0)
            while True:
                raw = source.read(4096)
                if not raw:
                    break
                feed(raw)
            feed(b"")
        if not blocks or not rate:
            raise RuntimeError("LAME no obtuvo muestras de audio")
        return np.concatenate(blocks, axis=0), rate
    finally:
        lib.hip_decode_exit(hip)


def get_audio_duration_seconds(file_path: str) -> float:
    spec = virtual_spec(file_path or "")
    if spec is not None:
        return VirtualAudio(spec, 44100).total/44100
    if not file_path or file_path.startswith("[") or file_path.lower().endswith(".rot"):
        return 0.0
    if not os.path.isfile(file_path):
        return 0.0
    fast = media_probe_native.duration(file_path)
    if fast is not None:
        return fast
    try:
        info = sf.info(file_path)
        if info and info.samplerate > 0:
            value = float(info.frames) / float(info.samplerate)
            media_probe_native.remember(file_path, value)
            return value
    except Exception:
        logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
        pass
    return 0.0


# Historial de carpetas aleatorias: cada carpeta recuerda lo ya sonado para no
# repetir hasta que haya sonado todo (al agotarse la bolsa se reinicia sin
# repetir la última pista).
_random_folder_played = {}
_random_folder_lock = threading.Lock()


def pick_random_audio_from_folder(folder_path: str):
    """Elige un audio al azar de la carpeta y sus subcarpetas. No repite hasta
    que han sonado todos; al reiniciar la bolsa evita repetir la última."""
    if not folder_path or not os.path.isdir(folder_path):
        return None
    try:
        for _ in range(2):
            listed = media_probe_native.audio_files_recursive(folder_path, AUDIO_EXTENSIONS)
            if not listed:
                return None
            key = os.path.normcase(os.path.abspath(folder_path))
            with _random_folder_lock:
                if len(_random_folder_played) > 512:
                    _random_folder_played.clear()
                played = _random_folder_played.setdefault(key, set())
                listed_set = set(listed)
                played &= listed_set
                available = [p for p in listed if p not in played]
                if not available:
                    played.clear()
                    available = listed
                choice = random.choice(available)
                if os.path.isfile(choice):
                    played.add(choice)
                    if len(listed_set) > 1 and played >= listed_set:
                        # Bolsa agotada: se reinicia conservando la última para
                        # que no suene dos veces seguidas.
                        played &= {choice}
                    return choice
            media_probe_native.invalidate_folder(folder_path)
        return None
    except Exception:
        logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
        return None


class DeckSignalBridge(QObject):
    track_finished = Signal(int, int)
    transition_ready = Signal(int, int)



def audible_edge(data, threshold, *, tail=False):
    """Refine only the detected boundary window when the padding is zero."""
    indices = np.flatnonzero(np.any(np.abs(data[:, :2]) >= threshold, axis=1))
    if not len(indices):
        return len(data) if tail else 0
    return int(indices[-1] + 1 if tail else indices[0])


def opening_impulse_onset(data, sample_rate, threshold):
    """Find music after a single short edge transient and a bounded quiet span.

    This is deliberately opt-in for automatic music transitions. Do not turn a
    succession of rhythmic attacks, a sustained soft lead-in or a file with
    only a short sound into a new start point.
    """
    width = round(sample_rate * .020)
    quiet = round(sample_rate * .080)
    longest_gap = round(sample_rate * 1.90)
    sustain = round(sample_rate * .050)
    step = max(1, round(sample_rate * .010))
    above = np.flatnonzero(np.any(np.abs(data[:, :2]) >= threshold, axis=1))
    if len(above) < 2 or above[0] > step:
        return None
    # A first segment ending more than 20 ms after its first audible sample is
    # not a pop. A continuous attack needs no probe over the rest of the file.
    after_impulse = int(above.searchsorted(above[0] + width))
    if not 0 < after_impulse < len(above):
        return None
    first = int(above[after_impulse])
    if not quiet <= first - int(above[after_impulse - 1]) <= longest_gap:
        return None
    if first + sustain >= len(data):
        return None
    # Protect an isolated hit followed by another isolated hit. The return
    # must be consistently present in all five consecutive 10 ms windows.
    bed = above[after_impulse:] - first
    counts = np.bincount(bed[bed < 5 * step] // step, minlength=5)
    if not np.all(counts >= max(1, step // 8)):
        return None
    return first

class AudioPlayerDeck:
    """Motor de reproducción independiente por canal (Principal, Sintonías, Auxiliar)."""

    def __init__(self, name: str, deck_num: int = 1, signal_bridge: DeckSignalBridge = None):
        self.name = name
        self.deck_num = deck_num
        self.source_id = f"deck_{deck_num}_{name}"
        self.current_track = "Detenido"
        self.is_playing = False
        self.stop_requested = threading.Event()
        self._stream_lock = threading.Lock()
        self._stream = None
        self._timeline = None
        self._play_token = 0
        self.signal_bridge = signal_bridge
        self.position_seconds = 0.0
        self.duration_seconds = 0.0
        self.fade_parameters = (0.0, 0.0, 0.0)
        self._handoff_fade = None
        self._handoff_pcm_anchor = None
        self._tail_pcm_anchor = None
        self._cue_anchor_from_eof = None

    def cue_anchor_from_eof(self, token):
        with self._stream_lock:
            if token != self._play_token or not self.is_playing:
                return None
            return self._cue_anchor_from_eof

    def schedule_tail_anchor(self, token, seconds_before_end, callback):
        """Report the actual submitted sample position within this track's tail."""
        with self._stream_lock:
            if self._play_token != token or not self.is_playing or self._timeline is None:
                return False
            self._tail_pcm_anchor = (seconds_before_end, callback)
            return True

    def begin_handoff_fade(self, token, seconds, on_first_faded_pcm=None):
        """An independent, sample-wise fade to zero for this playback only."""
        with self._stream_lock:
            if self._play_token != token or not self.is_playing:
                return False
            self._handoff_fade = (seconds, 0)
            self._handoff_pcm_anchor = on_first_faded_pcm
            return True

    def handoff_fade_finished(self, token):
        with self._stream_lock:
            return (self._play_token != token or not self.is_playing
                    or (self._handoff_fade is not None and self._handoff_fade[1] < 0))

    def seek_relative(self, seconds: float) -> bool:
        """Pide adelantar (+) o retroceder (-) dentro de la pista que suena. Lo aplica el bucle de audio."""
        with self._stream_lock:
            if not self.is_playing or self._timeline is None or self.duration_seconds <= 0:
                return False
            self._timeline.request_seek(seconds)
            return True

    def _stop_locked(self):
        self.stop_requested.set()
        if self._timeline is not None:
            self._timeline.stop()
        self.is_playing = False
        self.current_track = "Detenido"
        self._play_token += 1
        self._handoff_fade = None
        self._handoff_pcm_anchor = None
        self._tail_pcm_anchor = None
        if self._stream is not None:
            try:
                self._stream.abort()
            except Exception:
                logging.getLogger(__name__).exception("Error deteniendo la salida de audio")

    def stop(self):
        with self._stream_lock:
            self._stop_locked()

    def park_for_promo(self, token):
        """Stop submitting PCM but let already queued samples play to their end."""
        with self._stream_lock:
            if token != self._play_token or not self.is_playing:
                return None
            cursor = getattr(self,'_submitted_media',0.)
            at_end = self.duration_seconds > 0 and cursor >= self.duration_seconds
            self._stop_locked()
            return cursor,at_end

    def play_track(
        self,
        file_path: str,
        device_id: int,
        volume_pct: int = 100,
        engine=None,
        use_dsp: bool = False,
        send_to_broadcast: bool = True,
        config=None,
        fade_in=0.0, fade_out=0.0, overlap=0.0, trim_silence=False, silence_db=-50.0, on_started=None, on_error=None, fade_curve="linear", on_opened=None, earliest_pcm_at=None, preview_processor=None, prepared_audio=None, duration_cap=None, on_first_pcm=None, cut_fade=True, stream_tail_fade=False, prepared_stream=None,
        transition_on_tail=False, resume_at=None, drain_on_natural_end=False, handoff_cue=None,
        handoff_cue_advance=None, handoff_cue_preferred_advance=None, omit_opening_impulse=False,
    ):
        if preview_processor is not None and (engine is not None or send_to_broadcast or device_id is None or device_id < 0):
            raise ValueError("El Procesor de prueba solo admite una salida de preescucha independiente")
        stop_requested = threading.Event()
        margin_ms = silence_margin_ms(getattr(engine, "fade_settings", {})) if trim_silence else 0
        if trim_silence:
            folder_rule = getattr(engine, "folder_rule", None)
            silence_db = silence_threshold_for(folder_rule(file_path) if callable(folder_rule) else None, silence_db)
        configured_fade_out = float(fade_out)
        configured_advance = float(overlap if handoff_cue_advance is None else handoff_cue_advance)
        with self._stream_lock:
            self._stop_locked()
            if engine and engine.master_bus and send_to_broadcast:
                bus = engine.master_bus
                reset = getattr(bus,'reset_timed_deck_source',None) if earliest_pcm_at is not None else None
                (reset or bus.clear_source)(self.source_id)
            self.stop_requested = stop_requested
            self.volume_pct = volume_pct
            self.fade_parameters = (float(fade_in), float(fade_out), float(overlap))
            self.fade_curve = fade_curve
            self.is_playing = True
            self.current_track = file_path[len(STREAM_PREFIX):] if file_path.startswith(STREAM_PREFIX) else file_path
            self.position_seconds = 0.0
            self.duration_seconds = 0.0
            self.first_submit_at = None
            self._submitted_media = 0.
            self._cue_anchor_from_eof = None
            my_token = self._play_token

        def _run():
            local_stream = None
            processor = None
            file_stream = None
            stream_resampler = None
            track_reader = None
            timeline = None
            completed_normally = False
            mmcss = None
            underflows = 0
            remote_temp = None
            stream_reader = None
            try:
                target_dev = device_id if (device_id is not None and device_id >= 0) else None

                if device_id == -2 and engine and engine.master_bus:
                    native_sr = engine.master_bus.sample_rate
                    max_ch = 2
                else:
                    try:
                        dev_info = sd.query_devices(target_dev, 'output')
                        native_sr = int(dev_info.get('default_samplerate', 44100))
                        max_ch = int(dev_info.get('max_output_channels', 2))
                    except Exception:
                        logging.getLogger(__name__).exception("Error consultando dispositivo de salida")
                        native_sr = 44100
                        max_ch = 2

                stream_url = file_path[len(STREAM_PREFIX):] if file_path.startswith(STREAM_PREFIX) else None
                # Decode remote files to a temporary seekable WAV, not a RAM buffer.
                if stream_url is None and file_path.lower().startswith(("http://", "https://", "ftp://", "ftps://")):
                    import tempfile
                    remote_temp = tempfile.TemporaryDirectory(prefix="srb-audio-")
                    local_path = os.path.join(remote_temp.name, "audio.wav")
                    exe = find_ffmpeg()
                    if not exe:
                        raise RuntimeError("FFmpeg no disponible")
                    proc = subprocess.Popen([exe, "-nostdin", "-v", "error", "-rw_timeout", "15000000",
                                             "-i", resolve_remote_credentials(file_path), "-vn", "-ac", "2", "-ar", str(native_sr),
                                             "-c:a", "pcm_f32le", "-y", local_path],
                                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                    try:
                        while proc.poll() is None:
                            if my_token != self._play_token or stop_requested.wait(0.1):
                                return
                        if proc.returncode:
                            raise RuntimeError("No se pudo descargar o decodificar el archivo remoto")
                    finally:
                        stop_ffmpeg(proc)
                else:
                    local_path = file_path
                cue_in_scope = (handoff_cue is not None and local_path == file_path
                                and not stream_url and not resume_at
                                and handoff_cue.matches(local_path))
                prepared = prepared_audio(local_path) if prepared_audio is not None else None
                prepared_reader = None
                if prepared is not None:
                    from scheduled_audio_prep import PreparedStream
                    if isinstance(prepared, PreparedStream):
                        prepared_reader = prepared.acquire()
                        prepared = None
                # Stream native-rate long files without allocating the complete recording.
                total_frames = 0
                trim_origin_seconds = 0.0
                mp3_trim_preroll = False
                tail_reserve = 0
                confirmed_stream_end = False
                duration_hint = None
                spec = virtual_spec(file_path)
                virtual = VirtualAudio(spec, native_sr) if spec is not None else None
                if virtual is not None and spec.get("zero", True):
                    with self._stream_lock:
                        if my_token != self._play_token or stop_requested.is_set():
                            return
                        self.fade_parameters = (0.0, 0.0, 0.0)
                try:
                    if virtual is not None or stream_url is not None or prepared is not None:
                        raise _VirtualTrackError()
                    candidate = prepared_reader if prepared_reader is not None else sf.SoundFile(local_path)
                    if prepared_reader is not None or candidate.frames * candidate.channels * 4 > 32 * 1024 * 1024:
                        file_stream = candidate
                        samplerate = candidate.samplerate
                        first_frame, last_frame = 0, candidate.frames
                        if trim_silence:
                            window = max(1, int(samplerate * .01))
                            threshold = 10.0 ** (float(silence_db) / 20.0)
                            scanner = NativeTrackReader.open(sf, candidate, 0, last_frame, samplerate)

                            def cancelled():
                                return my_token != self._play_token or stop_requested.is_set()

                            # Scan groups of 10 ms windows with one read per group.
                            def scan_windows(reverse=False):
                                if scanner is not None:
                                    hit = scanner.scan(window, threshold, reverse, cancelled)
                                    if hit is not NotImplemented:
                                        return hit
                                count = (last_frame + window - 1) // window
                                cursor = count if reverse else 0
                                while (cursor > 0 if reverse else cursor < count):
                                    if cancelled():
                                        return None
                                    lo = max(0, cursor - 64) if reverse else cursor
                                    hi = cursor if reverse else min(count, cursor + 64)
                                    candidate.seek(lo * window)
                                    block = candidate.read((hi - lo) * window, dtype="float32", always_2d=True)[:, :2]
                                    if not len(block):
                                        return None
                                    hit = audible_window(block, window, threshold, reverse)
                                    if hit is not None:
                                        return (lo + hit) * window
                                    cursor = lo if reverse else hi
                                return None
                            first = scan_windows()
                            if my_token != self._play_token or stop_requested.is_set():
                                return
                            if first is not None:
                                last = scan_windows(True)
                                if my_token != self._play_token or stop_requested.is_set():
                                    return
                                if last is not None:
                                    margin = silence_margin_frames(samplerate, margin_ms)
                                    region_end = min(last_frame, last + window)
                                    if margin_ms == 0:
                                        candidate.seek(first)
                                        leading = candidate.read(min(window, last_frame - first), dtype="float32", always_2d=True)
                                        candidate.seek(last)
                                        trailing = candidate.read(region_end - last, dtype="float32", always_2d=True)
                                        first = first + audible_edge(leading, threshold)
                                        region_end = last + audible_edge(trailing, threshold, tail=True)
                                    if omit_opening_impulse and first <= int(samplerate * .060):
                                        candidate.seek(first)
                                        probe = candidate.read(min(round(samplerate * 2.05), region_end - first),
                                                               dtype="float32", always_2d=True)
                                        onset = opening_impulse_onset(probe, samplerate, threshold)
                                        if onset is not None:
                                            first += onset
                                            mp3_trim_preroll = local_path.lower().endswith('.mp3')
                                    first_frame = max(0, first - margin)
                                    last_frame = min(last_frame, region_end + margin)
                            scanner = None
                        trim_origin_seconds = first_frame / samplerate
                        if mp3_trim_preroll:
                            file_stream = candidate = _ContinuousMp3Reader(candidate)
                        seek_audio_boundary(candidate, first_frame, mp3_trim_preroll)
                        total_frames = last_frame - first_frame
                        if not mp3_trim_preroll:
                            track_reader = NativeTrackReader.open(sf, candidate, first_frame, last_frame, native_sr)
                        if track_reader is not None:
                            total_frames = track_reader.total
                            samplerate = native_sr
                        elif samplerate != native_sr and total_frames:
                            stream_resampler = _StreamingResampler(candidate, first_frame, last_frame, native_sr,
                                                                     mp3_trim_preroll=mp3_trim_preroll)
                            total_frames = stream_resampler.total
                            samplerate = native_sr
                    else:
                        candidate.close()
                except _VirtualTrackError:
                    pass
                except Exception:
                    logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
                    if file_stream is not None:
                        file_stream.close()
                        file_stream = None
                        stream_resampler = None
                        track_reader = None
                if virtual is not None:
                    samplerate = native_sr
                    total_frames = virtual.total
                elif stream_url is not None:
                    stream_reader = prepared_stream.take(native_sr) if prepared_stream is not None else None
                    if stream_reader is None:
                        stream_reader = StreamingTrackReader(stream_url, native_sr)
                    samplerate = native_sr
                    # Duración estimada (fundidos y solape); sin estimación, 6 h de
                    # margen y la pista termina al cerrarse el stream (fundido degradado).
                    duration_hint = _stream_duration_hints.get(stream_url)
                    if stream_tail_fade and configured_fade_out > 0:
                        tail_reserve = max(1, round(min(30, configured_fade_out) * native_sr))
                    total_frames = int((duration_hint if duration_hint and not tail_reserve else 6 * 3600) * native_sr)
                elif file_stream is None:
                    data, samplerate = prepared if prepared is not None else read_audio_file(local_path)
                    data = ensure_stereo_float32(data)
                    if not len(data):
                        raise RuntimeError('Archivo sin audio')
                    if trim_silence and len(data):
                        # Analizar ventanas de 10 ms y conservar el margen configurado.
                        window = max(1, int(samplerate * .01))
                        threshold = 10.0 ** (float(silence_db) / 20.0)
                        def audible(start):
                            return peak_level(data[start:start + window]) >= threshold
                        first = 0
                        while first < len(data) and not audible(first):
                            if my_token != self._play_token or stop_requested.is_set():
                                return
                            first += window
                        if first < len(data):
                            last = ((len(data) - 1) // window) * window
                            while last > first and not audible(last):
                                if my_token != self._play_token or stop_requested.is_set():
                                    return
                                last -= window
                            margin = silence_margin_frames(samplerate, margin_ms)
                            region_end = min(len(data), last + window)
                            if margin_ms == 0:
                                first = first + audible_edge(data[first:first + window], threshold)
                                region_end = last + audible_edge(data[last:region_end], threshold, tail=True)
                            if omit_opening_impulse and first <= int(samplerate * .060):
                                probe = data[first:min(region_end, first + round(samplerate * 2.05))]
                                onset = opening_impulse_onset(probe, samplerate, threshold)
                                if onset is not None:
                                    first += onset
                            trim_start = max(0, first - margin)
                            trim_origin_seconds = trim_start / samplerate
                            data = data[trim_start:min(len(data), region_end + margin)]
    
                    if samplerate != native_sr:
                        data = resample_stereo(data, samplerate, native_sr)
                        samplerate = native_sr
                    total_frames = len(data)
                if not total_frames:
                    raise RuntimeError("Archivo sin audio")
                clipped = False
                if duration_cap is not None and duration_cap > 0:
                    # Apply the block's remaining window inside the playback worker.
                    # No temporary WAV, and no synchronous decode on the Qt thread.
                    limit = max(1, int(duration_cap * samplerate))
                    clipped = limit < total_frames
                    total_frames = min(total_frames, limit)

                channels = min(2, max(1, max_ch))

                buffer_ms = normalize_local_playback_buffer_ms(getattr(config, 'audio_buffer_ms', 500))
                local_stream = None
                if device_id != -2 and native_audio_io.HAS_NATIVE:
                    # Salida nativa sobre PortAudio; sounddevice queda de respaldo
                    native_dev = target_dev if target_dev is not None else native_audio_io.default_output_device()
                    if native_dev is not None and native_dev >= 0:
                        try:
                            local_stream = native_audio_io.NativeOutputStream(
                                native_dev, samplerate, channels, 1024, buffer_ms / 1000.0)
                        except OSError:
                            logging.getLogger(__name__).warning(
                                "Salida nativa no disponible en %s, uso sounddevice", self.name)
                            local_stream = None
                if device_id != -2 and local_stream is None:
                    local_stream = sd.OutputStream(
                        samplerate=samplerate,
                        device=target_dev,
                        extra_settings=_shared_audio_settings(target_dev, 'output'),
                        channels=channels,
                        blocksize=1024,
                        dtype='float32',
                        latency=buffer_ms / 1000.0
                    )
                with self._stream_lock:
                    if my_token != self._play_token or stop_requested.is_set():
                        if local_stream is not None:
                            local_stream.close()
                        return
                    self._stream = local_stream
                if getattr(config, 'audio_mmcss_enabled', True):
                    mmcss = _enter_audio_mmcss()
                native_output = None
                if local_stream is not None:
                    local_stream.start()
                    if isinstance(local_stream, sd.OutputStream):
                        native_output = NativeBlockingOutput.open(sd, local_stream, channels)

                # The new deck can open/decode early; do not offer its PCM to
                # the mixer before the outgoing deck's requested handoff.
                entry_at = earliest_pcm_at() if callable(earliest_pcm_at) else earliest_pcm_at
                if entry_at is not None and _wait_for_pcm_entry(stop_requested, entry_at):
                    return
                reserve = 0.14 if local_stream is None and send_to_broadcast and engine and engine.master_bus else 0.0
                base = min(total_frames,max(0,round((resume_at or 0.)*samplerate)))
                if base and file_stream is not None and track_reader is None and stream_resampler is None:
                    seek_audio_boundary(file_stream, first_frame + base, mp3_trim_preroll)
                cue_lead = None
                if cue_in_scope and not clipped and not tail_reserve and not virtual and handoff_cue.matches(local_path):
                    cue_frame = preferred_audible_anchor(
                        handoff_cue, total_frames=total_frames, sample_rate=samplerate,
                        advance=configured_advance, preferred=handoff_cue_preferred_advance,
                        start_seconds=trim_origin_seconds)
                    if cue_frame is not None:
                        cue_lead = (total_frames - cue_frame) / samplerate
                    else:
                        # A verified cue refuses this crossing. Falling back
                        # to the same requested lead from EOF can still cross
                        # the protected audio. Prepare early, release at EOF.
                        cue_lead = 0.
                        logging.getLogger('programme').warning(
                            'Fundido: el adelanto solicitado no respeta el punto protegido; entrada al terminar el audio.')
                timeline = DeckTimeline(samplerate,total_frames-base,local_stream is None,reserve,stop_requested)
                with self._stream_lock:
                    if my_token != self._play_token or stop_requested.is_set():
                        return
                    self._timeline = timeline
                    self._cue_anchor_from_eof = cue_lead
                    self.duration_seconds = duration_hint if tail_reserve and duration_hint else total_frames / samplerate
                if on_opened is not None:
                    try:
                        on_opened()
                    except Exception:
                        logging.getLogger(__name__).error("Error interno: on_opened", exc_info=True)
                pos = base
                block_size = 1024
                duck_factor = 1.0

                while pos < total_frames and my_token == self._play_token and not stop_requested.is_set():
                    # Seeks: la línea de tiempo (nativa) acumula y acota el destino;
                    # el cerrojo cubre la consulta y el recambio para no perder seeks.
                    with self._stream_lock:
                        target = timeline.poll_seek(pos)
                        if target is not None and target != pos:
                            self.first_submit_at = None
                            if cue_lead is not None:
                                cue_lead = self._cue_anchor_from_eof = None
                                self._tail_pcm_anchor = None
                            if file_stream is not None and track_reader is None and stream_resampler is None:
                                seek_audio_boundary(file_stream, first_frame + target, mp3_trim_preroll)
                            base = target
                            pos = target
                            new_timeline = DeckTimeline(samplerate, total_frames - base, local_stream is None, reserve, stop_requested)
                            if my_token != self._play_token or stop_requested.is_set():
                                break
                            self._timeline = new_timeline
                            timeline = new_timeline
                            self.position_seconds = pos / samplerate
                    if self.deck_num != 92 and engine and engine.is_ducking_needed() and send_to_broadcast:
                        att_pct = getattr(config, 'ducking_attenuation_pct', 30) if config else 30
                        target_duck = att_pct / 100.0
                    else:
                        target_duck = 1.0

                    if virtual is not None:
                        raw = virtual.read(pos, block_size)
                    elif stream_reader is not None:
                        raw = stream_reader.read(min(block_size, total_frames - pos), reserve=tail_reserve,
                                                 cancelled=stop_requested if tail_reserve else None)
                        remaining = stream_reader.remaining_if_eof() if tail_reserve and not confirmed_stream_end else None
                        if remaining is not None:
                            # Use actual decoded length rather than an RSS duration that may be rounded or wrong.
                            total_frames = pos + len(raw) + remaining
                            confirmed_stream_end = True
                            with self._stream_lock:
                                if my_token != self._play_token or stop_requested.is_set():
                                    break
                                self.duration_seconds = total_frames / samplerate
                    elif track_reader is not None:
                        raw = track_reader.read(pos, min(block_size, total_frames - pos))
                    elif stream_resampler is not None:
                        raw = stream_resampler.read(pos, min(block_size, total_frames - pos))
                    elif file_stream is not None:
                        raw = ensure_stereo_float32(file_stream.read(min(block_size, total_frames - pos), dtype='float32', always_2d=True))
                    else:
                        raw = data[pos:pos + block_size]
                    if clipped:
                        raw = raw[:total_frames - pos]
                    if not len(raw):
                        break
                    fade_in, fade_out, overlap = self.fade_parameters
                    curve = getattr(self, 'fade_curve', 'linear')
                    if clipped:
                        if cut_fade:
                            fade_out = min(fade_out if fade_out > 0 else .25, total_frames / samplerate)
                        else:
                            fade_out = 0
                    chunk, duck_factor = process_deck_audio(
                        raw, duck_factor, target_duck, 1.0 if preview_processor is not None else self.volume_pct / 100.0, pos,
                        total_frames, fade_in * samplerate, fade_out * samplerate, curve,
                    )
                    flat = chunk.copy() if use_dsp and engine and engine.dsp and getattr(engine.dsp, 'enabled', False) else chunk
                    if use_dsp and engine and engine.dsp and getattr(engine.dsp, 'enabled', False):
                        try:
                            chunk = engine.dsp.process_master(chunk, sample_rate=samplerate)
                        except Exception:
                            logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
                            pass

                    chunk = ensure_stereo_float32(chunk)
                    if preview_processor is not None:
                        if processor is None:
                            processor = preview_processor(samplerate)
                        chunk = processor.process(chunk)
                        # The listening knob is after the DSP, as in the WAV comparison.
                        np.multiply(chunk, self.volume_pct / 100.0, out=chunk)
                        np.clip(chunk, -1.0, 1.0, out=chunk)
                    handoff = self._handoff_fade
                    if handoff is not None:
                        seconds, sent = handoff
                        frames = max(1, round(seconds * samplerate))
                        if sent < 0:
                            chunk.fill(0)
                            if flat is not chunk:
                                flat.fill(0)
                        else:
                            gain = np.maximum(0, 1 - (sent + np.arange(len(chunk))) / frames)
                            chunk *= gain[:, np.newaxis]
                            if flat is not chunk:
                                flat *= gain[:, np.newaxis]

                    if my_token != self._play_token or stop_requested.is_set():
                        break

                    if native_output is not None:
                        if native_output.write(chunk):
                            underflows += 1
                    elif local_stream is not None:
                        out_chunk = chunk[:, :1] if channels == 1 else chunk
                        if local_stream.write(np.ascontiguousarray(out_chunk, dtype=np.float32)):
                            underflows += 1

                    first_pcm_at = None
                    fade_anchor = tail_anchor = None
                    with self._stream_lock:
                        if my_token != self._play_token or stop_requested.is_set():
                            break
                        if send_to_broadcast and engine and engine.master_bus:
                            if self.first_submit_at is None and ((pos == 0 and base == 0) or resume_at is not None):
                                first_pcm_at = time.monotonic()
                                self.first_submit_at = first_pcm_at - pos / samplerate
                            if (handoff is not None and self._handoff_fade is handoff
                                    and sent == 0 and self._handoff_pcm_anchor is not None):
                                bus = engine.master_bus
                                queued = bus.source_buffer_frames(self.source_id)
                                fade_anchor = (self._handoff_pcm_anchor, time.monotonic(), queued / max(1,bus.sample_rate))
                                self._handoff_pcm_anchor = None
                            if self._tail_pcm_anchor is not None:
                                lead, callback = self._tail_pcm_anchor
                                sample = max(0,total_frames-round(lead*samplerate))
                                if pos+len(chunk) >= sample:
                                    bus = engine.master_bus
                                    queued_seconds = bus.source_buffer_frames(self.source_id) / max(1,bus.sample_rate)
                                    offset = (sample-pos) / samplerate
                                    tail_anchor = (callback, time.monotonic()+queued_seconds+offset, offset)
                                    self._tail_pcm_anchor = None
                            # The ingress gate reads the current outgoing write cursor;
                            # arm it before adding this block, not after advancing it.
                            if fade_anchor is not None:
                                callback, at, reserve = fade_anchor
                                callback(at, reserve)
                            if tail_anchor is not None:
                                callback, at, offset = tail_anchor
                                callback(at, offset)
                            engine.master_bus.submit_audio(self.source_id, chunk, samplerate, dry=flat)
                            self._submitted_media = (pos + len(chunk)) / samplerate
                        if handoff is not None and self._handoff_fade is handoff and sent >= 0:
                            self._handoff_fade = (seconds, -1 if sent + len(chunk) >= frames else sent + len(chunk))

                    if first_pcm_at is not None and on_first_pcm is not None:
                        on_first_pcm(my_token, first_pcm_at)
                    if pos == 0 and on_started is not None:
                        on_started()
                    # A protected auto-hour may pre-stage music for exact EOF
                    # without turning a zero overlap into an audio overlap.
                    signal_lead = max(overlap, .20 if transition_on_tail else 0., cue_lead or 0.)
                    if transition_on_tail or cue_lead is not None:
                        progress = timeline.advance(len(chunk), signal_lead, self.signal_bridge is not None, hourly=True)
                    else:
                        progress = timeline.advance(len(chunk), signal_lead, self.signal_bridge is not None)
                    if progress is None:
                        break
                    pos, transition = progress
                    pos += base
                    with self._stream_lock:
                        if my_token != self._play_token or stop_requested.is_set():
                            break
                        self.position_seconds = pos / samplerate
                    if transition and self.signal_bridge is not None:
                        self.signal_bridge.transition_ready.emit(self.deck_num, my_token)

                if my_token == self._play_token and not stop_requested.is_set():
                    completed_normally = timeline.finish()
                    if completed_normally and drain_on_natural_end and send_to_broadcast and engine is not None:
                        # A natural-end callback may otherwise start the next
                        # event and clear a partly consumed final mix block.
                        bus = engine.master_bus
                        until = time.monotonic() + .35
                        while (my_token == self._play_token and not stop_requested.is_set()
                               and bus.source_buffer_frames(self.source_id)):
                            left = until-time.monotonic()
                            if left <= 0:
                                logging.getLogger(__name__).warning('Fin natural con PCM pendiente tras 350 ms')
                                break
                            stop_requested.wait(min(.002,left))

            except Exception as e:
                logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
                print(f"Error en reproducción: {e}")
                if on_error is not None and my_token == self._play_token and not stop_requested.is_set():
                    on_error(str(e))
                if not stop_requested.is_set():
                    completed_normally = True
            finally:
                if processor is not None:
                    processor.close()
                if file_stream is not None:
                    file_stream.close()
                if stream_reader is not None:
                    stream_reader.report_end(expected=duration_hint, deck=self.deck_num, token=my_token,
                                             cancelled=my_token != self._play_token or stop_requested.is_set())
                    stream_reader.stop()
                if remote_temp is not None:
                    remote_temp.cleanup()
                if mmcss:
                    mmcss[0].AvRevertMmThreadCharacteristics(mmcss[1])
                if underflows:
                    logging.getLogger(__name__).warning('Audio: %s cortes de búfer en %s', underflows, self.name)
                with self._stream_lock:
                    if self._stream is local_stream:
                        self._stream = None
                    if self._timeline is timeline:
                        self._timeline = None
                if local_stream is not None:
                    try:
                        local_stream.stop()
                        local_stream.close()
                    except Exception:
                        logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
                        pass

                with self._stream_lock:
                    if my_token == self._play_token:
                        if engine and engine.master_bus and send_to_broadcast and not completed_normally:
                            engine.master_bus.clear_source(self.source_id)
                        if not stop_requested.is_set():
                            self.is_playing = False
                            self.current_track = "Detenido"
                            if completed_normally and self.signal_bridge is not None:
                                self.signal_bridge.track_finished.emit(self.deck_num, my_token)

        threading.Thread(target=_run, daemon=True).start()


class DeckListWidget(QListWidget):
    """Lista navegable con identidad accesible estable y estado independiente."""
    activated_key = Signal()

    def __init__(self, deck_title: str, parent=None):
        super().__init__(parent)
        self.deck_title = deck_title
        self._spoken_message = ""
        self._announce_deck_on_focus = False
        self.setFocusPolicy(Qt.StrongFocus)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setMinimumHeight(72)
        self.setAccessibleName(deck_title)
        self._speak_timer = QTimer(self)
        self._speak_timer.setSingleShot(True)
        self._speak_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._speak_timer.setInterval(10)
        self._speak_timer.timeout.connect(self._speak_if_focused)

    def set_tracks(self, entries):
        entries = list(entries)
        old = [(self.item(i).data(Qt.UserRole), self.item(i).text()) for i in range(self.count())]
        if old == entries:
            return
        row = self.currentRow()
        if [x[0] for x in old] == [x[0] for x in entries]:
            for i, (_, label) in enumerate(entries):
                if self.item(i).text() != label:
                    self.item(i).setText(label)
            return
        marked_paths = {self.item(i).data(Qt.UserRole) for i in range(self.count()) if self.item(i).data(Qt.UserRole + 1)}
        focused_path = self.currentItem().data(Qt.UserRole) if self.currentItem() else None
        self.setUpdatesEnabled(False)
        self.clear()
        for path, label in entries:
            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, path)
            item.setData(Qt.UserRole + 1, path in marked_paths)
            item.setCheckState(Qt.Checked if path in marked_paths else Qt.Unchecked)
            self.addItem(item)
        if entries:
            matching = [i for i, (path, _) in enumerate(entries) if path == focused_path]
            selected_row = min(matching, key=lambda i: abs(i-row)) if matching else max(0, min(row, len(entries)-1))
            self.setCurrentRow(selected_row)
        self.setUpdatesEnabled(True)

    def keyboardSearch(self, search):
        pass

    def keyPressEvent(self, event):
        clear_marks = (event.key() == Qt.Key_A and
                       event.modifiers() == (Qt.ControlModifier | Qt.ShiftModifier))
        if clear_marks or event.matches(QKeySequence.StandardKey.SelectAll):
            for i in range(self.count()):
                item = self.item(i)
                item.setData(Qt.UserRole + 1, not clear_marks)
                item.setCheckState(Qt.Unchecked if clear_marks else Qt.Checked)
            if clear_marks:
                self.clearSelection()  # Conserva la pista bajo el cursor.
            message = "Ninguna pista seleccionada" if clear_marks else f"{self.count()} pistas seleccionadas"
            accessibility.speak_player(message, interrupt=True)
            event.accept()
            return
        if event.key() == Qt.Key_Space:
            item = self.currentItem()
            if item is not None:
                marked = not bool(item.data(Qt.UserRole + 1))
                item.setData(Qt.UserRole + 1, marked)
                item.setCheckState(Qt.Checked if marked else Qt.Unchecked)
                accessibility.speak_player(item.text() + (", seleccionada" if marked else ", deseleccionada"), interrupt=True)
            event.accept()
            return
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.activated_key.emit()
            event.accept()
            return
        if (event.key() in (Qt.Key_PageUp, Qt.Key_PageDown)
                and event.modifiers() == Qt.ControlModifier):
            # Ctrl+AvPág: adelantar; Ctrl+RePág: retroceder (el salto se configura en Opciones > Sistema, 5 s por defecto) dentro de la pista que suena.
            seek = getattr(self.window(), "_seek_deck_from_key", None)
            if seek is not None:
                seek(self.deck_title, 1 if event.key() == Qt.Key_PageDown else -1)
                event.accept()
                return
        super().keyPressEvent(event)
        if event.key() in (Qt.Key_Up, Qt.Key_Down, Qt.Key_Left, Qt.Key_Right,
                           Qt.Key_Home, Qt.Key_End, Qt.Key_PageUp, Qt.Key_PageDown):
            self._announce_deck_on_focus = False
            self._speak_timer.start()

    def set_status(self, track_or_status, state_label="", duration_sec=0.0,
                   play_time_str="", is_random=False):
        self._spoken_message = f"{track_or_status}, {state_label}".strip(", ")
        # No reemplazar las pistas ni el nombre accesible al cambiar de estado.

    def _speak_if_focused(self):
        if accessibility is not None and (self.hasFocus() or self.viewport().hasFocus()):
            item = self.currentItem()
            msg = "Sin pistas"
            if item:
                label, sep, track_type = item.text().rpartition(" | Tipo de pista: ")
                state = ", seleccionada" if item.data(Qt.UserRole + 1) else ", no seleccionada"
                msg = (label.replace(" | ", ", ") + state + ", Tipo de pista: " + track_type) if sep else item.text().replace(" | ", ", ") + state
            if self._announce_deck_on_focus:
                msg = f"{self.deck_title}, {msg}"
            self._announce_deck_on_focus = False
            accessibility.speak_player(msg, interrupt=True)

    def focusInEvent(self, event):
        super().focusInEvent(event)
        if self.count() and self.currentRow() < 0:
            self.setCurrentRow(0)
        self._announce_deck_on_focus = True
        self._speak_timer.start()

    def focusOutEvent(self, event):
        self._speak_timer.stop()
        self._announce_deck_on_focus = False
        super().focusOutEvent(event)
