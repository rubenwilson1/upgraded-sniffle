import json
import unittest

import numpy as np

try:
    import player
except Exception:  # sin PySide6/sounddevice en este entorno
    player = None


def _spec(**kw):
    base = {"freq": 1000, "duration": 100, "volume": 100}
    base.update(kw)
    return "[SRB-PIPS:" + json.dumps(base) + "]"


@unittest.skipIf(player is None, 'player no importable aquí')
class TimePipsTest(unittest.TestCase):
    def test_structure_and_length(self):
        va = player.VirtualAudio(player.virtual_spec(_spec()), 44100)
        self.assertEqual(va.total, 5 * 44100 + 5 * 4410)
        data = va.read(0, va.total)
        self.assertEqual(data.shape, (va.total, 2))
        active = np.abs(data[:, 0]) > 1e-6
        # cinco cortos de 100 ms y uno largo de 500 ms (sin contar cruces por cero)
        for k in range(5):
            seg = active[k * 44100:(k + 1) * 44100]
            self.assertAlmostEqual(seg.sum() / 44100, 0.1, delta=0.005)
            self.assertFalse(seg[4410:].any())
        last = active[5 * 44100:]
        self.assertAlmostEqual(last.sum() / 44100, 0.5, delta=0.005)

    def test_frequency_and_volume(self):
        va = player.VirtualAudio(player.virtual_spec(_spec(freq=1000, volume=50)), 44100)
        data = va.read(0, 4410)[:, 0]
        self.assertAlmostEqual(float(np.abs(data).max()), 0.5, delta=0.01)
        spectrum = np.abs(np.fft.rfft(data[441:3969]))
        peak = np.argmax(spectrum) * 44100 / 3528
        self.assertAlmostEqual(peak, 1000, delta=30)

    def test_chunked_equals_whole(self):
        va = player.VirtualAudio(player.virtual_spec(_spec(freq=800, duration=60)), 44100)
        whole = va.read(0, va.total)
        parts = np.concatenate([va.read(p, min(1000, va.total - p)) for p in range(0, va.total, 1000)])
        self.assertTrue(np.allclose(whole, parts))

    def test_invalid(self):
        for bad in (_spec(freq=5), _spec(duration=500), _spec(volume=200)):
            with self.assertRaises(ValueError):
                player.virtual_spec(bad)

    def test_duration_helper(self):
        self.assertAlmostEqual(player.get_audio_duration_seconds(_spec()), 5.5, places=3)


if __name__ == "__main__":
    unittest.main()
