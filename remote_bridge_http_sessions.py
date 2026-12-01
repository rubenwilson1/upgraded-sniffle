"""Session and bounded listener queues for reverse HTTP distribution."""
import queue
import threading
import uuid
import time


class Audience:
    def __init__(self, mount):
        self.mount = mount
        self.id = uuid.uuid4().hex
        self.audio = queue.Queue(maxsize=80)
        self.closed = threading.Event()

    def close(self):
        self.closed.set()

    def push(self, chunk):
        if not self.closed.is_set():
            try:
                self.audio.put_nowait(chunk)
            except queue.Full:
                self.close()


class OriginSession:
    def __init__(self, username, frames):
        self.username = username
        self.frames = frames
        self.lock = threading.RLock()
        self.closed = threading.Event()
        self.audience = {}
        self.pending = {}
        self.titles = {}
        self.traffic = {}
        self.started = time.monotonic()

    def authorize(self, mount, headers, secure, timeout=10):
        listener = Audience(mount)
        reply = queue.Queue(maxsize=1)
        with self.lock:
            if self.closed.is_set():
                raise ConnectionError("Origin disconnected")
            self.pending[listener.id] = reply
        try:
            self.frames.send_control({"op": "authorize", "id": listener.id,
                                      "mount": mount, "headers": headers,
                                      "secure": secure})
            result = reply.get(timeout=timeout)
            if result.get("status") == 200:
                with self.lock:
                    if self.closed.is_set():
                        raise ConnectionError("Origin disconnected")
                    self.audience[listener.id] = listener
                    self.titles.setdefault(mount, result.get('title', ''))
                return result, listener
            return result, None
        finally:
            with self.lock:
                self.pending.pop(listener.id, None)
                admitted = listener.id in self.audience
            if not admitted:
                self.frames.send_control({"op": "release", "id": listener.id})

    def authorization_result(self, message):
        with self.lock:
            reply = self.pending.get(message.get("id"))
            if reply is not None:
                try:
                    reply.put_nowait(message)
                except queue.Full:
                    pass

    def metadata(self, mount, title):
        if isinstance(mount, str) and isinstance(title, str):
            with self.lock:
                self.titles[mount] = title[:4096]

    def title(self, mount):
        with self.lock:
            return self.titles.get(mount, "")

    def broadcast(self, mount, chunk):
        with self.lock:
            self.traffic.setdefault(mount, [0, 0])[0] += len(chunk)
            listeners = [a for a in self.audience.values() if a.mount == mount]
        for listener in listeners:
            listener.push(chunk)

    def record_sent(self, mount, size):
        with self.lock:
            self.traffic.setdefault(mount, [0, 0])[1] += size

    def statistics(self):
        with self.lock:
            mounts = {mount: 0 for mount in self.traffic}
            for listener in self.audience.values():
                if not listener.closed.is_set():
                    mounts[listener.mount] = mounts.get(listener.mount, 0) + 1
            return {"username": self.username, "listeners": sum(mounts.values()),
                    "uptime_seconds": time.monotonic() - self.started,
                    "mounts": [{"mount": mount, "listeners": count,
                                "title": self.titles.get(mount, ""),
                                "received_bytes": self.traffic.get(mount, [0, 0])[0],
                                "sent_bytes": self.traffic.get(mount, [0, 0])[1]}
                               for mount, count in sorted(mounts.items())]}

    def release(self, listener):
        listener.close()
        with self.lock:
            removed = self.audience.pop(listener.id, None)
        if removed is not None and not self.closed.is_set():
            self.frames.send_control({"op": "release", "id": listener.id})

    def close(self):
        with self.lock:
            self.closed.set()
            for listener in self.audience.values():
                listener.close()
            self.audience.clear()
            for reply in self.pending.values():
                try:
                    reply.put_nowait({"status": 503})
                except queue.Full:
                    pass


class OriginRegistry:
    def __init__(self):
        self.lock = threading.RLock()
        self.sessions = {}

    def register(self, session):
        with self.lock:
            if session.username in self.sessions:
                raise ValueError("Origin already connected")
            self.sessions[session.username] = session

    def statistics(self):
        with self.lock:
            sessions = list(self.sessions.values())
        origins = [session.statistics() for session in sessions if not session.closed.is_set()]
        return {"origins": origins, "listeners": sum(item["listeners"] for item in origins)}

    def get(self, username):
        with self.lock:
            return self.sessions.get(username)

    def remove(self, session):
        with self.lock:
            if self.sessions.get(session.username) is session:
                del self.sessions[session.username]
        session.close()
