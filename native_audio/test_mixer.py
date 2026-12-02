import unittest
import numpy as np
import native_mixer

class NativeMixerTests(unittest.TestCase):
    def test_native_loaded(self):
        self.assertIsNotNone(native_mixer._lib)

    def test_scalar_and_envelope(self):
        rng = np.random.default_rng(42)
        for frames in (1, 50, 256, 1024):
            src = rng.uniform(-1, 1, (frames, 2)).astype(np.float32)
            initial = rng.uniform(-1, 1, (frames, 2)).astype(np.float32)
            for gain in (0., 1., -0.5, 0.35, np.linspace(0, 1, frames, dtype=np.float32)[:, None]):
                dst = initial.copy()
                self.assertTrue(native_mixer.mix_add(dst, src, gain))
                np.testing.assert_allclose(dst, initial + src * gain, rtol=1e-6, atol=2e-7)

    def test_remote_resampling(self):
        rng = np.random.default_rng(42)
        for count in (1, 1012, 1024, 1036):
            src = rng.uniform(-1, 1, (count, 2)).astype(np.float32)
            for frames in (1, 1024):
                expected = np.column_stack([np.interp(np.linspace(0, count-1, frames), np.arange(count), src[:, ch]) for ch in range(2)]).astype(np.float32)
                actual = native_mixer.resample_stereo(src, frames)
                self.assertIsNotNone(actual)
                np.testing.assert_allclose(actual, expected, rtol=1e-6, atol=2e-7)

    def test_native_queue(self):
        q = native_mixer.NativeAudioQueue()
        a = np.arange(12, dtype=np.float32).reshape(6, 2)
        b = a + 100
        q.append(a)
        q.append(b)
        self.assertEqual(q.frames, 12)
        np.testing.assert_array_equal(q.read(2), a[:2])
        self.assertEqual(q.frames, 10)
        q.drop()
        self.assertEqual(q.frames, 6)
        self.assertEqual(len(q), 1)
        np.testing.assert_array_equal(q.read(8), np.vstack((b, np.zeros((2, 2), dtype=np.float32))))
        self.assertEqual(q.frames, 0)
        self.assertEqual(len(q), 0)

    def test_unsupported_layout(self):
        dst = np.zeros((32, 2), dtype=np.float32)
        src = np.zeros((32, 4), dtype=np.float32)[:, ::2]
        self.assertFalse(native_mixer.mix_add(dst, src, 1.))
        self.assertFalse(native_mixer.mix_add(dst, src.astype(np.float64), 1.))
        np.testing.assert_array_equal(dst, 0)

if __name__ == "__main__":
    unittest.main()
