class PersistentURLStreamManager:
    def __init__(self):
        self.active_streams = {}

    def start_stream(self, stream_id: str, url: str, buffer_size: int = 5):
        self.active_streams[stream_id] = {"url": url, "buffer": buffer_size, "running": True}

    def stop_stream(self, stream_id: str):
        if stream_id in self.active_streams:
            self.active_streams[stream_id]["running"] = False
