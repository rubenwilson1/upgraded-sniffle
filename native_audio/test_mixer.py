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

    def test_unsupported_layout(self):
        dst = np.zeros((32, 2), dtype=np.float32)
        src = np.zeros((32, 4), dtype=np.float32)[:, ::2]
        self.assertFalse(native_mixer.mix_add(dst, src, 1.))
        self.assertFalse(native_mixer.mix_add(dst, src.astype(np.float64), 1.))
        np.testing.assert_array_equal(dst, 0)

if __name__ == "__main__":
    unittest.main()
