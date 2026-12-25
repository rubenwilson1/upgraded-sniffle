"""Remote audio routing primitives. No network or UI activation yet."""
from dataclasses import dataclass, field
import logging
import math
import threading
import numpy as np
from native_mixer import mix_add, remote_fade, peak_level, scale_audio, sanitize_clip_inplace, receiver_state, mix_programme

RECEIVER_COUNT = 10
REMOTE_LISTEN_OUTPUTS = frozenset(("monitor", "monitor2"))
REMOTE_BUFFER_MIN_MS = 25
REMOTE_BUFFER_DEFAULT_MS = 200  # Rubén, 15 dic 2026: +100 ms sobre el búfer anterior (100) por cortes pequeños


def normalize_remote_buffer_ms(value):
    try:
        return max(REMOTE_BUFFER_MIN_MS, min(3000, int(float(value))))
    except (TypeError, ValueError, OverflowError):
        return REMOTE_BUFFER_DEFAULT_MS

def remote_event_silence(event):
    """None keeps the receiver's existing settings; explicit Off overrides them."""
    mode = event.get("remote_silence_mode")
    if mode not in ("on", "off"):
        return None
    def bounded(key, default, low, high):
        try:
            value = float(event.get(key, default))
            return max(low, min(high, value)) if math.isfinite(value) else default
        except (TypeError, ValueError, OverflowError):
            return default
    return (mode == "on", bounded("remote_silence_db", -55.0, -90.0, -10.0),
            bounded("remote_silence_seconds", 2.0, 0.1, 60.0))


def effective_remote_silence(receiver):
    # A temporary override never changes the saved monitoring configuration.
    override = getattr(receiver, "event_silence", None)
    if override is not None and receiver.automatic_active:
        return override
    return receiver.silence_enabled, receiver.silence_db, receiver.silence_seconds


@dataclass
class ReceiverConfig:
    name: str
    address: str = ""
    token: str = ""
    username: str = ""
    fingerprint: str = ""
    bridge_host: str = ""
    bridge_port: str = "8766"
    bridge_username: str = ""
    bridge_password: str = ""
    bridge_fingerprint: str = ""
    bridge_room: str = ""
    mode: str = "automatic"
    bitrate: int = 128000
    monitor_destinations: set = field(default_factory=set)
    enabled: bool = False
    muted: bool = True
    manual_active: bool = False
    automatic_active: bool = False
    volume: float = 1.0
    destinations: set = field(default_factory=set)
    silence_enabled: bool = False
    silence_db: float = -55.0
    silence_seconds: float = 2.0
    event_silence: tuple | None = field(default=None, init=False, repr=False)
    fade_in: float = 0.0
    fade_out: float = 0.0
    buffer_ms: int = REMOTE_BUFFER_DEFAULT_MS

class RemoteAudioRouter:
    """Mix explicitly selected sources only; never enable automatic return."""
    def __init__(self):
        self.receivers = [ReceiverConfig(f"Recepción remota {i+1}")
                          for i in range(RECEIVER_COUNT)]
        self._buffer_policy_v1 = True
        self._previous_receiver_buffers = None
        self.server_enabled = False
        self.send_sources = set()
        self._lock = threading.RLock()
        self._silence_frames = [0] * RECEIVER_COUNT
        self._silent = [False] * RECEIVER_COUNT
        self._detector_settings = [effective_remote_silence(receiver) for receiver in self.receivers]
        self._fade_gain = [0.0] * RECEIVER_COUNT

    def set_receiver_enabled(self, index, enabled):
        if not 0 <= index < RECEIVER_COUNT:
            raise IndexError("Recepción remota fuera de rango")
        with self._lock:
            self.receivers[index].enabled = bool(enabled)
            self._silence_frames[index] = 0
            self._silent[index] = False
            self._fade_gain[index] = 0.0

    def set_receiver_muted(self, index, muted):
        if not 0 <= index < RECEIVER_COUNT:
            raise IndexError("Recepción remota fuera de rango")
        with self._lock:
            receiver = self.receivers[index]
            receiver.manual_active = not bool(muted)
            self._update_muted(index, receiver)

    def set_receiver_automatic(self, index, active, event=None):
        with self._lock:
            receiver = self.receivers[index]
            if not active:
                receiver.event_silence = None
            elif event is not None:
                receiver.event_silence = remote_event_silence(event)
            receiver.automatic_active = bool(active)
            self._silence_settings(index, receiver)
            self._update_muted(index, receiver)

    def _update_muted(self, index, receiver):
        # Punto único donde cambia si el audio del receptor entra en la mezcla:
        # silenciado = ni manual ni automática. Se registra cada cambio efectivo.
        was_muted = receiver.muted
        receiver.muted = not (receiver.manual_active or receiver.automatic_active)
        if was_muted != receiver.muted:
            logging.getLogger("programme").warning(
                "Recepción remota %d (%s): su audio %s la mezcla de emisión",
                index + 1, receiver.name, "sale de" if receiver.muted else "entra en")

    def toggle_receiver(self, index):
        if not 0 <= index < RECEIVER_COUNT:
            raise IndexError("Recepción remota fuera de rango")
        with self._lock:
            receiver = self.receivers[index]
            receiver.enabled = not receiver.enabled
            return receiver.enabled

    def _silence_settings(self, index, receiver):
        settings = effective_remote_silence(receiver)
        if settings != self._detector_settings[index]:
            self._detector_settings[index] = settings
            self._silence_frames[index] = 0
            self._silent[index] = False
        return settings

    def advance_missing_audio(self, index, frames, sample_rate):
        """Advance silence and fade state without allocating discarded PCM."""
        with self._lock:
            receiver = self.receivers[index]
            silence_enabled, _, silence_seconds = self._silence_settings(index, receiver)
            native = receiver_state(
                self._silence_frames[index], self._fade_gain[index], frames,
                receiver.enabled and silence_enabled, True, 0.0, 0.0,
                sample_rate * silence_seconds, max(1.0, receiver.fade_out * sample_rate) if receiver.fade_out > 0 else 0.0,
            )
            if native is not None:
                self._silence_frames[index], self._silent[index], self._fade_gain[index] = native
                return self._silent[index]
            if not receiver.enabled or not silence_enabled:
                self._silence_frames[index] = 0
                self._silent[index] = False
            else:
                self._silence_frames[index] += frames
                self._silent[index] = self._silence_frames[index] >= sample_rate * silence_seconds
            start = self._fade_gain[index]
            if receiver.fade_out <= 0 or start == 0.0:
                self._fade_gain[index] = 0.0
            else:
                # Match the existing envelope's final sample calculation.
                step = -1.0 / max(1.0, receiver.fade_out * sample_rate)
                self._fade_gain[index] = float(np.float32(min(1.0, max(0.0, start + step * frames))))
            return self._silent[index]

    def detect_silence(self, index, pcm, sample_rate):
        """Return current silence state; recover on the first audible block."""
        with self._lock:
            receiver = self.receivers[index]
            silence_enabled, silence_db, silence_seconds = self._silence_settings(index, receiver)
            if not receiver.enabled or not silence_enabled:
                self._silence_frames[index] = 0
                self._silent[index] = False
                return False
            block = np.asarray(pcm, dtype=np.float32)
            peak = peak_level(block) if block.size else 0.0
            threshold = 10 ** (silence_db / 20)
            native = receiver_state(
                self._silence_frames[index], self._fade_gain[index], len(block), True, False,
                peak, threshold, sample_rate * silence_seconds, 0.0,
            )
            if native is not None:
                self._silence_frames[index], self._silent[index], _ = native
                return self._silent[index]
            if peak >= threshold:
                self._silence_frames[index] = 0
                self._silent[index] = False
            else:
                self._silence_frames[index] += len(block)
                self._silent[index] = self._silence_frames[index] >= sample_rate * silence_seconds
            return self._silent[index]

    def apply_fade(self, index, pcm, sample_rate, audible=True):
        """Advance a sample-based envelope independently for each reception."""
        block = np.asarray(pcm, dtype=np.float32)
        with self._lock:
            receiver = self.receivers[index]
            target = 1.0 if audible and receiver.enabled and not receiver.muted else 0.0
            start = self._fade_gain[index]
            duration = receiver.fade_in if target > start else receiver.fade_out
            if duration <= 0 or start == target:
                self._fade_gain[index] = target
                return block.copy() if target == 1.0 else scale_audio(block, target)
            step = 1.0 / max(1.0, duration * sample_rate)
            direction = 1.0 if target > start else -1.0
            output, last = remote_fade(block, start, direction * step)
            self._fade_gain[index] = last
            return output

    def route_received(self, index, pcm, automatic_destinations=()):
        """Return destination blocks; caller supplies aligned float PCM."""
        if not 0 <= index < RECEIVER_COUNT:
            raise IndexError("Recepción remota fuera de rango")
        with self._lock:
            receiver = self.receivers[index]
            if not receiver.enabled or receiver.muted:
                return {}
            destinations = set()
            if receiver.automatic_active:
                destinations.update(automatic_destinations)
            volume = max(0.0, min(1.0, float(receiver.volume)))
        if not destinations:
            return {}
        source = np.asarray(pcm, dtype=np.float32)
        block = source.copy() if volume == 1.0 else scale_audio(source, volume)
        # Each destination owns its block; avoid an extra copy for the first.
        first = destinations.pop()
        return {first: block, **{destination: block.copy() for destination in destinations}}

    def mix_for_server(self, sources, frames, channels=2):
        """Sources are synchronized blocks at the same sample rate.
        Remote sources use keys remote:1 through remote:10.
        """
        result = np.zeros((frames, channels), dtype=np.float32)
        with self._lock:
            if not self.server_enabled:
                return result
            selected = set(self.send_sources)
            for i, receiver in enumerate(self.receivers, 1):
                if not receiver.enabled or receiver.muted:
                    selected.discard(f"remote:{i}")
        inputs = []
        for key in selected:
            if key not in sources:
                continue
            block = np.asarray(sources[key], dtype=np.float32)
            if block.shape != result.shape:
                raise ValueError(f"Formato PCM incompatible: {key}")
            inputs.append((block, 1.0))
        if not mix_programme(result, inputs):
            for block, gain in inputs:
                if not mix_add(result, block, gain):
                    result += block
        return sanitize_clip_inplace(result)

    def export_config(self):
        with self._lock:
            return {
                "send_sources": sorted(self.send_sources),
                "receiver_buffer_policy_v1": self._buffer_policy_v1,
                **({"previous_receiver_buffers": self._previous_receiver_buffers}
                   if self._previous_receiver_buffers is not None else {}),
                "receivers": [
                    {"name": x.name, "address": x.address, "token": x.token, "username": x.username, "fingerprint": x.fingerprint, "mode": x.mode, "bitrate": x.bitrate, "monitor_destinations": sorted(x.monitor_destinations),
                     "bridge_host": x.bridge_host, "bridge_port": x.bridge_port, "bridge_username": x.bridge_username, "bridge_password": x.bridge_password, "bridge_fingerprint": x.bridge_fingerprint, "bridge_room": x.bridge_room, "fade_in": x.fade_in, "fade_out": x.fade_out, "buffer_ms": x.buffer_ms, "silence_enabled": x.silence_enabled, "silence_db": x.silence_db, "silence_seconds": x.silence_seconds, "volume": x.volume, "destinations": sorted(x.destinations)}
                    for x in self.receivers
                ],
            }

    def load_config(self, config):
        """Restore settings without automatically opening audio connections."""
        if not isinstance(config, dict):
            raise ValueError("Configuración remota inválida")
        receivers = config.get("receivers", [])
        if not isinstance(receivers, list):
            raise ValueError("Lista de recepciones inválida")
        previous = config.get("previous_receiver_buffers")
        if not isinstance(previous, list) and receivers:
            previous = [item.get("buffer_ms") if isinstance(item, dict) and
                        type(item.get("buffer_ms")) in (int, str) else None
                        for item in receivers[:RECEIVER_COUNT]]
        restored = []
        for i in range(RECEIVER_COUNT):
            raw = receivers[i] if i < len(receivers) else {}
            if not isinstance(raw, dict):
                raw = {}
            mode = raw.get("mode", "automatic")
            if mode not in ("automatic", "direct", "bridge"):
                mode = "automatic"
            try:
                volume = max(0.0, min(1.0, float(raw.get("volume", 1.0))))
            except (TypeError, ValueError):
                volume = 1.0
            try:
                silence_db = max(-90.0, min(-10.0, float(raw.get('silence_db', -55))))
                silence_seconds = max(0.1, min(60.0, float(raw.get('silence_seconds', 2))))
            except (TypeError, ValueError):
                silence_db, silence_seconds = -55.0, 2.0
            try:
                fade_in = max(0.0, min(30.0, float(raw.get("fade_in", 0))))
                fade_out = max(0.0, min(30.0, float(raw.get("fade_out", 0))))
            except (TypeError, ValueError):
                fade_in = fade_out = 0.0
            bitrate = raw.get("bitrate", 128000)
            if type(bitrate) is not int:
                bitrate = 128000
            destinations = raw.get("destinations", [])
            restored.append(ReceiverConfig(
                name=str(raw.get("name") or f"Recepción remota {i+1}"),
                address=str(raw.get("address", "")), token=str(raw.get("token", "")), username=str(raw.get("username", "")), fingerprint=str(raw.get("fingerprint", "")), mode=mode, bitrate=bitrate, monitor_destinations={x for x in raw.get("monitor_destinations", []) if isinstance(x, str) and (x in ("principal", "master2", "monitor", "monitor2", "recording") or x.startswith("encoder:"))},
                bridge_host=str(raw.get("bridge_host", "")),
                bridge_port=str(raw.get("bridge_port", "8766")),
                bridge_username=str(raw.get("bridge_username", "")),
                bridge_password=str(raw.get("bridge_password", "")),
                bridge_fingerprint=str(raw.get("bridge_fingerprint", "")),
                bridge_room=str(raw.get("bridge_room", "")),
                fade_in=fade_in, fade_out=fade_out, buffer_ms=REMOTE_BUFFER_DEFAULT_MS,
                silence_enabled=bool(raw.get('silence_enabled', False)),
                silence_db=silence_db, silence_seconds=silence_seconds,
                volume=volume, destinations={x for x in destinations if isinstance(x, str)}
                if isinstance(destinations, list) else set()))
        sources = config.get("send_sources", [])
        with self._lock:
            self.receivers = restored
            self._previous_receiver_buffers = previous if isinstance(previous, list) else None
            self.send_sources = {x for x in sources if isinstance(x, str)} if isinstance(sources, list) else set()
            self.server_enabled = False
