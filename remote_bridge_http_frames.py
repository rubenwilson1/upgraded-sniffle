"""Framed transport shared by distribution bridge and integrated origin."""
import json
import struct
import threading

HEADER = struct.Struct("!BI")
CONTROL = 1
AUDIO = 2
MAX_CONTROL = 65536
MAX_AUDIO = 262144


def read_exact(connection, size):
    result = bytearray()
    while len(result) < size:
        chunk = connection.recv(size - len(result))
        if not chunk:
            raise EOFError("Distribution tunnel closed")
        result.extend(chunk)
    return bytes(result)


class TunnelFrames:
    def __init__(self, connection):
        self.connection = connection
        self._write_lock = threading.Lock()

    def _send(self, kind, payload):
        limit = MAX_CONTROL if kind == CONTROL else MAX_AUDIO
        if not payload or len(payload) > limit:
            raise ValueError("Invalid tunnel frame size")
        with self._write_lock:
            self.connection.sendall(HEADER.pack(kind, len(payload)) + payload)

    def send_control(self, message):
        if not isinstance(message, dict):
            raise ValueError("Expected control object")
        self._send(CONTROL, json.dumps(message, ensure_ascii=False,
                                      separators=(",", ":")).encode("utf-8"))

    def send_audio(self, mount, data):
        name = mount.encode("utf-8")
        if not name or len(name) > 1024 or not data:
            raise ValueError("Invalid audio frame")
        self._send(AUDIO, struct.pack("!H", len(name)) + name + data)

    def receive(self):
        kind, size = HEADER.unpack(read_exact(self.connection, HEADER.size))
        if kind not in (CONTROL, AUDIO):
            raise ValueError("Unknown tunnel frame")
        limit = MAX_CONTROL if kind == CONTROL else MAX_AUDIO
        if not 0 < size <= limit:
            raise ValueError("Invalid tunnel frame size")
        payload = read_exact(self.connection, size)
        if kind == CONTROL:
            message = json.loads(payload.decode("utf-8"))
            if not isinstance(message, dict):
                raise ValueError("Invalid control object")
            return kind, message
        if len(payload) < 3:
            raise ValueError("Invalid audio frame")
        length = struct.unpack("!H", payload[:2])[0]
        if not 0 < length <= 1024 or len(payload) <= length + 2:
            raise ValueError("Invalid mount length")
        return kind, (payload[2:2+length].decode("utf-8"), payload[2+length:])
