"""Remote audio routing primitives. No network or UI activation yet."""
from dataclasses import dataclass, field
import threading
import numpy as np

RECEIVER_COUNT = 10

@dataclass
class ReceiverConfig:
    name: str
    address: str = ""
    mode: str = "automatic"
    enabled: bool = False
    volume: float = 1.0
    destinations: set = field(default_factory=set)

class RemoteAudioRouter:
    """Mix explicitly selected sources only; never enable automatic return."""
    def __init__(self):
        self.receivers = [ReceiverConfig(f"Recepción remota {i+1}")
                          for i in range(RECEIVER_COUNT)]
        self.server_enabled = False
        self.send_sources = set()
        self._lock = threading.RLock()

    def set_receiver_enabled(self, index, enabled):
        if not 0 <= index < RECEIVER_COUNT:
            raise IndexError("Recepción remota fuera de rango")
        with self._lock:
            self.receivers[index].enabled = bool(enabled)

    def toggle_receiver(self, index):
        if not 0 <= index < RECEIVER_COUNT:
            raise IndexError("Recepción remota fuera de rango")
        with self._lock:
            receiver = self.receivers[index]
            receiver.enabled = not receiver.enabled
            return receiver.enabled

    def route_received(self, index, pcm):
        """Return destination blocks; caller supplies aligned float PCM."""
        if not 0 <= index < RECEIVER_COUNT:
            raise IndexError("Recepción remota fuera de rango")
        with self._lock:
            receiver = self.receivers[index]
            if not receiver.enabled:
                return {}
            destinations = tuple(receiver.destinations)
            volume = max(0.0, min(1.0, float(receiver.volume)))
        block = np.asarray(pcm, dtype=np.float32) * volume
        return {destination: block.copy() for destination in destinations}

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
                if not receiver.enabled:
                    selected.discard(f"remote:{i}")
        for key in selected:
            if key not in sources:
                continue
            block = np.asarray(sources[key], dtype=np.float32)
            if block.shape != result.shape:
                raise ValueError(f"Formato PCM incompatible: {key}")
            result += block
        np.nan_to_num(result, copy=False, nan=0.0, posinf=1.0, neginf=-1.0)
        return np.clip(result, -1.0, 1.0)
