"""El ajuste de reloj del receptor remoto no debe modular el tono."""
import os, sys, unittest
from unittest.mock import patch
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import native_mixer

BLOCK, TARGET = 1024, 10710


class JitterPlan(unittest.TestCase):
    def counts(self, availables):
        return [native_mixer.remote_jitter_plan(a, TARGET, BLOCK, True)[1] for a in availables]

    def test_dead_band_keeps_block_size(self):
        # Ráfagas de red que mueven el búfer +-50 ms no cambian la velocidad.
        for a in range(TARGET - 2205, TARGET + 2206, 55):
            self.assertEqual(native_mixer.remote_jitter_plan(a, TARGET, BLOCK, True), (1, BLOCK), a)

    def test_outside_band_is_one_sample(self):
        # Fuera de la zona muerta y hasta 100 ms más: una muestra por bloque (0,1 %).
        for a in (TARGET + 2300, TARGET + 6000):
            self.assertEqual(native_mixer.remote_jitter_plan(a, TARGET, BLOCK, True)[1], BLOCK + 1)
        for a in (TARGET - 2300, TARGET - 6000):
            self.assertEqual(native_mixer.remote_jitter_plan(a, TARGET, BLOCK, True)[1], BLOCK - 1)

    def test_burst_pattern_never_exceeds_one_sample(self):
        pattern = [TARGET + d for d in (0, 1800, -1500, 2100, -2000, 900, -300, 1500)] * 50
        for count in self.counts(pattern):
            self.assertEqual(count, BLOCK)

    def test_large_deviation_recovers_faster_but_capped(self):
        count = native_mixer.remote_jitter_plan(TARGET + 30000, TARGET, BLOCK, True)[1]
        self.assertEqual(count, BLOCK + 12)
        count = native_mixer.remote_jitter_plan(5000, TARGET, BLOCK, True)[1]
        self.assertTrue(BLOCK - 12 <= count < BLOCK)

    def test_native_matches_python_fallback(self):
        for available in range(0, 64000, 997):
            args = available, TARGET, BLOCK, True
            actual = native_mixer.remote_jitter_plan(*args)
            with patch.object(native_mixer, "_lib", None):
                self.assertEqual(actual, native_mixer.remote_jitter_plan(*args), available)


if __name__ == "__main__":
    unittest.main()
