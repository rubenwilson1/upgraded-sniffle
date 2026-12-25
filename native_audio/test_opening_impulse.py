"""Keep the edge correction separate from musical starts and decoder behavior."""
from pathlib import Path
import tempfile
import unittest

import numpy as np
import soundfile as sf

from player import _ContinuousMp3Reader, _StreamingResampler, opening_impulse_onset, seek_audio_boundary


class OpeningImpulse(unittest.TestCase):
    rate = 44100
    threshold = 10**(-50/20)

    def setUp(self):
        self.audio = np.zeros((self.rate * 3, 2), dtype=np.float32)

    def tone(self, start, end, gain=.25, frequency=1031):
        first, last = round(self.rate*start), round(self.rate*end)
        self.audio[first:last] = (gain * np.sin(2*np.pi*frequency*np.arange(last-first)/self.rate))[:, None]

    def result(self):
        return opening_impulse_onset(self.audio[:round(2.05*self.rate)], self.rate, self.threshold)

    def test_rejects_an_isolated_edge_impulse_before_music(self):
        for start in (.220, 1.8):
            with self.subTest(start=start):
                self.audio.fill(0)
                self.tone(0, .014, gain=.09, frequency=137)
                self.tone(start, 2.4)
                self.assertLessEqual(abs(self.result()-round(start*self.rate)), 1)

    def test_keeps_soft_intro_solo_hit_and_rhythmic_hits(self):
        for shape in ('soft', 'solo', 'rhythm', 'sustained'):
            with self.subTest(shape=shape):
                self.audio.fill(0)
                if shape == 'soft':
                    self.tone(0, .110, gain=.009)
                    self.tone(.25, .45)
                elif shape == 'solo':
                    self.tone(0, .014)
                elif shape == 'rhythm':
                    for t in (0, .10, .20, .30):
                        self.tone(t, t+.012)
                else:
                    self.tone(0, .200)
                    self.tone(.40, 1.)
                self.assertIsNone(self.result())

    def test_mp3_trim_prefix_and_resampling_preserve_sequential_pcm(self):
        self.tone(.030, .043, gain=.09, frequency=137)
        self.tone(.220, 3.)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'input.mp3'
            sf.write(path, self.audio, self.rate)
            full, _ = sf.read(path, dtype='float32', always_2d=True)
            first = round(.22*self.rate)
            with sf.SoundFile(path) as source:
                source.seek(len(full) - 2048)
                source.read(1024)
                read = _ContinuousMp3Reader(source)
                seek_audio_boundary(read, first, True)
                np.testing.assert_array_equal(read.read(1024, dtype='float32', always_2d=True), full[first:first+1024])
                r = _StreamingResampler(read, first, len(full), 48000, mp3_trim_preroll=True)
                blocks = np.concatenate([r.read(pos, 1024) for pos in range(0, 65536, 1024)])
                positions = np.arange(len(blocks), dtype=np.float64) * r.scale
                ref = np.column_stack([np.interp(positions, np.arange(len(full)-first), full[first:,i]) for i in (0,1)])
                np.testing.assert_allclose(blocks, ref, atol=2.e-6, rtol=0)
