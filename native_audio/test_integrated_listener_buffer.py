"""Listener headroom only: no extra startup history or waiting for a fill."""
import queue
import unittest
from unittest.mock import patch

import native_mixer
import server


class BuiltinListenerBuffer(unittest.TestCase):
    def check_queue(self, hub):
        with patch.object(server.NativeAudienceHub, 'open', return_value=hub):
            mount = server.MountPointState('/fixture')
        # A full, already-playing stream still gives new listeners 40 chunks.
        for i in range(50):
            mount.broadcast(bytes([i]))
        listener = mount.add_listener()
        self.assertEqual([listener.get(timeout=.01) for _ in range(40)], [bytes([i]) for i in range(10, 50)])
        with self.assertRaises(queue.Empty):
            listener.get(timeout=.01)
        # An up-to-date listener gets the next packet without waiting for more.
        mount.broadcast(b'x')
        self.assertEqual(listener.get(timeout=.01), b'x')
        # With a stalled listener, preserve the most recent 96 chunks, not 80.
        for i in range(100):
            mount.broadcast(bytes([i]))
        self.assertEqual([listener.get(timeout=.01) for _ in range(96)], [bytes([i]) for i in range(4, 100)])
        with self.assertRaises(queue.Empty):
            listener.get(timeout=.01)
        mount.remove_listener(listener)

    def test_python_queue(self):
        self.check_queue(None)

    def test_native_audience_queue(self):
        lib = getattr(native_mixer, '_lib', None)
        if lib is None or not hasattr(lib, 'srb_audience_create'):
            self.skipTest('Biblioteca sin cola de oyentes nativa')
        self.check_queue(native_mixer.NativeAudienceHub(lib, 40))
