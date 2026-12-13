from collections import deque

LOCAL_PLAYBACK_BUFFER_OPTIONS_MS = (50, 75, 100, 150, 200, 250, 500, 1000, 2000)
# (visible name, persisted key, local buffer preset)
LOCAL_PLAYBACK_BUFFER_PRESETS = (
    ("Bajo consumo", "low", 200),
    ("Equilibrado", "balanced", 150),
    ("Alto consumo", "high", 100),
    ("Agresivo", "aggressive", 50),
)
LOCAL_PLAYBACK_BUFFER_BY_PROFILE = {key: ms for _, key, ms in LOCAL_PLAYBACK_BUFFER_PRESETS}


def load_local_playback_buffer_ms(audio):
    value = audio.get("audio_buffer_ms", 100)
    if not audio.get("local_latency_v2", False) and value == 500:
        return 100
    return normalize_local_playback_buffer_ms(value, fallback=100)


def normalize_local_playback_buffer_ms(value, fallback=500):
    try:
        ms = int(value)
    except (TypeError, ValueError, OverflowError):
        return fallback
    if ms == 25:
        return 50
    return ms if ms in LOCAL_PLAYBACK_BUFFER_OPTIONS_MS else fallback

class AudioChunkBuffer:
    """Chunk queue with constant-time frame accounting; caller owns locking."""
    def __init__(self):
        self._chunks = deque()
        self.frames = 0

    def __bool__(self):
        return bool(self._chunks)

    def __len__(self):
        return len(self._chunks)

    def __iter__(self):
        return iter(self._chunks)

    def __getitem__(self, index):
        return self._chunks[index]

    def __setitem__(self, index, chunk):
        old = self._chunks[index]
        self._chunks[index] = chunk
        self.frames += len(chunk) - len(old)

    def append(self, chunk):
        self._chunks.append(chunk)
        self.frames += len(chunk)

    def popleft(self):
        chunk = self._chunks.popleft()
        self.frames -= len(chunk)
        return chunk


def drain_frames(buf):
    """Extrae TODOS los fotogramas disponibles de un buffer remoto.

    Acepta AudioChunkBuffer (deque de trozos) o NativeAudioQueue (cola nativa).
    Devuelve un array (n, 2) float32 o None si no hay nada. El motor de ciclo
    C++ lleva su propio jitter: necesita los fotogramas crudos, no bloques.
    """
    import numpy as np
    n = buf.frames
    if not n:
        return None
    read = getattr(buf, "read", None)
    if read is not None:  # NativeAudioQueue
        return read(n)
    out = np.empty((n, 2), dtype=np.float32)
    pos = 0
    while pos < n:
        head = buf[0]
        take = min(len(head), n - pos)
        out[pos:pos + take] = head[:take]
        pos += take
        if take == len(head):
            buf.popleft()
        else:
            buf[0] = head[take:]
    return out
