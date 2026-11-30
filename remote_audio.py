"""Remote audio routing primitives. No network or UI activation yet."""
from dataclasses import dataclass, field
import threading
import numpy as np

RECEIVER_COUNT = 10

@dataclass
class ReceiverConfig:
    name: str
    address: str = ""
    token: str = ""
    fingerprint: str = ""
    bridge_host: str = ""
    bridge_port: str = "8766"
    bridge_token: str = ""
    bridge_fingerprint: str = ""
    bridge_room: str = ""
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

    def export_config(self):
        with self._lock:
            return {
                "send_sources": sorted(self.send_sources),
                "receivers": [
                    {"name": x.name, "address": x.address, "token": x.token, "fingerprint": x.fingerprint, "mode": x.mode,
                     "bridge_host": x.bridge_host, "bridge_port": x.bridge_port, "bridge_token": x.bridge_token, "bridge_fingerprint": x.bridge_fingerprint, "bridge_room": x.bridge_room, "volume": x.volume, "destinations": sorted(x.destinations)}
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
            destinations = raw.get("destinations", [])
            restored.append(ReceiverConfig(
                name=str(raw.get("name") or f"Recepción remota {i+1}"),
                address=str(raw.get("address", "")), token=str(raw.get("token", "")), fingerprint=str(raw.get("fingerprint", "")), mode=mode,
                bridge_host=str(raw.get("bridge_host", "")),
                bridge_port=str(raw.get("bridge_port", "8766")),
                bridge_token=str(raw.get("bridge_token", "")),
                bridge_fingerprint=str(raw.get("bridge_fingerprint", "")),
                bridge_room=str(raw.get("bridge_room", "")),
                volume=volume, destinations={x for x in destinations if isinstance(x, str)}
                if isinstance(destinations, list) else set()))
        sources = config.get("send_sources", [])
        with self._lock:
            self.receivers = restored
            self.send_sources = {x for x in sources if isinstance(x, str)} if isinstance(sources, list) else set()
            self.server_enabled = False
