"""Reenvio nativo bus -> reproduccion (fase c1): el hilo C++ mueve bloques
de una NativeBusQueue a una NativePlaybackQueue con el mismo comportamiento
que put_nowait (descarta y cuenta overflow si no cabe)."""
import os
import sys
import time
import unittest

import numpy as np

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, ROOT)
import native_mixer
from native_mixer import NativeBusQueue, NativePipe, NativePlaybackQueue

FRAMES = 8


def _block(value):
    return np.full((FRAMES, 2), value, dtype=np.float32)


def _render(pb, frames):
    out = np.zeros((frames, 2), dtype=np.float32)
    got = pb.render(out)
    return out[:got]


@unittest.skipIf(native_mixer._lib is None, "sin libreria nativa")
class NativePipeTest(unittest.TestCase):

    def _parts(self, bus_cap=4, pb_cap=64):
        bus = NativeBusQueue(native_mixer._lib, FRAMES, bus_cap)
        pb = NativePlaybackQueue(pb_cap)
        pipe = NativePipe(bus, pb)
        self.addCleanup(bus.close)
        self.addCleanup(pipe.close)
        return bus, pb, pipe

    def test_pipe_forwards_blocks_in_order(self):
        bus, pb, pipe = self._parts()
        for i in range(1, 4):
            bus.push_latest(_block(float(i)))
        time.sleep(0.3)
        out = _render(pb, 3 * FRAMES)
        self.assertEqual(len(out), 3 * FRAMES)
        for i in range(1, 4):
            np.testing.assert_array_equal(
                out[(i - 1) * FRAMES:i * FRAMES], _block(float(i)))
        self.assertEqual(pipe.take_overflow(), 0)

    def test_priority_toggle_preserves_worker_pcm_and_handle(self):
        bus, pb, pipe = self._parts()
        before = pipe.handle
        for enabled, value in ((True, .25), (False, .75)):
            pipe.set_mmcss(enabled)
            want = int(enabled and sys.platform=='win32')
            end = time.monotonic()+1
            while pipe.mmcss_state()!=want and time.monotonic()<end:
                time.sleep(.01)
            self.assertEqual(pipe.mmcss_state(), want)
            self.assertEqual(pipe.handle, before)
            bus.push_latest(_block(value))
            time.sleep(.15)
            np.testing.assert_array_equal(_render(pb, FRAMES), _block(value))
        self.assertEqual(pipe.take_overflow(), 0)

    def test_pipe_drops_when_playback_full_and_counts(self):
        bus, pb, pipe = self._parts(pb_cap=1)  # cabe 1 bloque
        for i in range(1, 5):
            bus.push_latest(_block(float(i)))
        time.sleep(0.5)
        overflow = pipe.take_overflow()
        kept = _render(pb, 4 * FRAMES)
        self.assertLessEqual(len(kept) + overflow * FRAMES, 4 * FRAMES)
        self.assertGreaterEqual(overflow, 2)

    def test_pipe_destroy_with_blocked_take_does_not_hang(self):
        bus, pb, pipe = self._parts()
        time.sleep(0.05)  # el hilo esta bloqueado en take
        started = time.monotonic()
        pipe.close()
        self.assertLess(time.monotonic() - started, 1.0)

    def test_pipe_rejects_foreign_objects(self):
        bus = NativeBusQueue(native_mixer._lib, FRAMES, 4)
        self.addCleanup(bus.close)
        with self.assertRaises(RuntimeError):
            NativePipe(bus, bus)
        with self.assertRaises(RuntimeError):
            NativePipe(object(), object())


if __name__ == "__main__":
    unittest.main()
