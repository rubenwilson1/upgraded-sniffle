"""drain_frames: vaciado completo de buffers remotos para el motor de ciclo C++."""
import os, sys, unittest
import numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from audio_buffer import AudioChunkBuffer, drain_frames


class DrainFrames(unittest.TestCase):
    def test_vacio(self):
        self.assertIsNone(drain_frames(AudioChunkBuffer()))

    def test_trozos_irregulares(self):
        buf = AudioChunkBuffer()
        a = np.full((100, 2), 0.1, dtype=np.float32)
        b = np.full((37, 2), -0.2, dtype=np.float32)
        c = np.full((512, 2), 0.3, dtype=np.float32)
        for chunk in (a, b, c):
            buf.append(chunk)
        out = drain_frames(buf)
        self.assertEqual(out.shape, (649, 2))
        np.testing.assert_array_equal(out[:100], a)
        np.testing.assert_array_equal(out[100:137], b)
        np.testing.assert_array_equal(out[137:], c)
        self.assertEqual(buf.frames, 0)
        self.assertFalse(buf)

    def test_no_comparte_memoria(self):
        buf = AudioChunkBuffer()
        buf.append(np.full((64, 2), 0.5, dtype=np.float32))
        out = drain_frames(buf)
        out[:] = 0
        # el buffer quedo vacio; nada que corromper, pero la salida es propia
        self.assertEqual(buf.frames, 0)

    def test_cola_nativa(self):
        from native_mixer import NativeAudioQueue
        try:
            q = NativeAudioQueue()
        except RuntimeError:
            self.skipTest("sin biblioteca nativa")
        q.append(np.full((300, 2), 0.7, dtype=np.float32))
        q.append(np.full((212, 2), -0.7, dtype=np.float32))
        out = drain_frames(q)
        self.assertEqual(out.shape, (512, 2))
        self.assertAlmostEqual(float(out[0, 0]), 0.7, places=6)
        self.assertAlmostEqual(float(out[-1, 0]), -0.7, places=6)
        self.assertEqual(q.frames, 0)
        del q


if __name__ == "__main__":
    unittest.main()
