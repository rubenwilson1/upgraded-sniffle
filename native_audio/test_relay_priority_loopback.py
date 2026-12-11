"""Isolated test of decoded relay audio at the bus, never a hardware output."""
from functools import partial
import http.server
from pathlib import Path
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import importlib.util


def _priority_fixture():
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("priority_fixture", root / "tests/test_event_priority_dispatch.py")
    fixture = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fixture)
    return fixture


def load_tests(loader, suite, pattern):
    suite.addTests(loader.loadTestsFromTestCase(_priority_fixture().PriorityDispatchTests))
    return suite


@unittest.skipUnless(sys.platform == "win32", "Uses the Windows native relay buffer")
class WindowsRelayPriorityLoopback(unittest.TestCase):
    def test_decoded_relay_stays_muted_until_local_high_priority_finishes(self):
        import numpy as np
        import stream_manager as sm

        root = Path(__file__).resolve().parents[1]
        state = _priority_fixture().PriorityDispatchTests()
        state.setUp()
        app, deck = state.app, state.deck
        ffmpeg = root / "ffmpeg.exe"
        self.assertTrue(ffmpeg.is_file() or shutil.which("ffmpeg"), "FFmpeg required")
        ffmpeg = str(ffmpeg) if ffmpeg.is_file() else shutil.which("ffmpeg")
        notified, decoded, native = queue.Queue(), queue.Queue(), threading.Event()

        class Bus:
            def clear_source(self, source):
                pass

            def submit_audio(self, source, audio, rate):
                decoded.put((source, rate, float(np.max(np.abs(audio)))))

            def source_buffer_frames(self, source):
                return min(decoded.qsize() * 2205, 4410)

        class Handler(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *args):
                pass

        original = sm.NativeRelayBuffer

        def track_native(*args):
            buffer = original(*args)
            native.set()
            return buffer

        with tempfile.TemporaryDirectory() as folder, patch.object(sm, "NativeRelayBuffer", track_native):
            subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i",
                            "sine=frequency=661:sample_rate=44100", "-t", "25", "-ac", "2",
                            "-b:a", "128k", str(Path(folder) / "test.mp3")], check=True, timeout=10)
            httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), partial(Handler, directory=folder))
            server = threading.Thread(target=httpd.serve_forever, daemon=True)
            server.start()
            bus = Bus()
            relay = sm.PersistentURLStreamManager(bus, notified.put)
            app.relay, app.audio_engine.master_bus = relay, bus
            app._relay_metadata_event = {"priority": "Baja"}
            app._relay_connecting = True
            deck.is_playing = True
            app._hidden_event_playback = (deck, deck._play_token)
            app._local_event_priority = (app._hidden_event_playback, 1)
            try:
                self.assertTrue(relay.start_stream(f"http://127.0.0.1:{httpd.server_port}/test.mp3", -2))
                self.assertEqual(notified.get(timeout=15), "live")
                self.assertTrue(native.is_set(), "NativeRelayBuffer fell back instead of running")
                app._relay_changed("live")
                self.assertTrue(relay.priority_hold.is_set())
                self.assertTrue(deck.is_playing)
                with self.assertRaises(queue.Empty):
                    decoded.get(timeout=.6)
                deck.is_playing = False
                app._resume_relay_after_priority_event()
                source, rate, peak = decoded.get(timeout=5)
                self.assertEqual((source, rate), ("relay", 44100))
                self.assertGreater(peak, 0)
            finally:
                relay.stop_stream()
                if relay.thread is not None:
                    relay.thread.join(10)
                httpd.shutdown()
                httpd.server_close()
            self.assertFalse(relay.thread.is_alive())
