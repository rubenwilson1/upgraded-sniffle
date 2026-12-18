from pathlib import Path
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'packaging'/'diagnostics'))
from pcm_handoff_fit import handoff_fit, verified_disjoint_handoff


class PcmHandoffFit(unittest.TestCase):
    def test_clean_cut_and_real_overlap_in_same_10_ms_bin(self):
        rate, window = 48000, 480
        t = np.arange(11*window)/rate
        frequencies = (317,1031)
        left,right = (0.25*np.sin(2*np.pi*freq*t+.5) for freq in frequencies)
        boundary = int(5.5*window)
        for overlap in (0,48,120):
            with self.subTest(samples=overlap):
                samples=np.copy(left)
                samples[boundary:] = 0
                samples[boundary-overlap:] += right[boundary-overlap:]
                found = handoff_fit(samples,rate,frequencies,np.array([2,3,4,5]),np.array([5,6,7,8]),window)
                self.assertEqual(found['overlap']['samples'],overlap)
                self.assertLess(found['overlap']['rms'], 0.00001)
                self.assertEqual(verified_disjoint_handoff(samples, rate, frequencies, [2,3,4,5], [5,6,7,8], window), overlap==0)
                if overlap:
                    self.assertGreater(found['cut']['rms'],.04)

    def test_clean_gap_is_not_reported_as_overlap(self):
        rate, window = 48000, 480
        t = np.arange(11*window)/rate
        left,right = (.25*np.sin(2*np.pi*f*t) for f in (521,787))
        left[2640:] = 0
        right[:2700] = 0
        found=handoff_fit(left+right,rate,(521,787),[3,4,5],[5,6,7],window)
        self.assertEqual(found['gap']['samples'],60)
        self.assertLess(found['gap']['rms'], .00001)
        self.assertGreater(found['overlap']['rms'], .03)

    def test_quantized_split_must_still_fit_exactly(self):
        rate, window = 44100, 441
        t = np.arange(11*window)/rate
        freqs=(229,521)
        left,right = (.28*np.sin(2*np.pi*f*t) for f in freqs)
        for split in (5*window+12,5*window+239,5*window+400):
            with self.subTest(split=split):
                observed=np.r_[left[:split],right[split:]]
                pcm=np.round(observed*32768)/32768
                self.assertTrue(verified_disjoint_handoff(pcm,rate,freqs,[3,4,5],[5,6,7],window))
                pcm[split-44:split] += right[split-44:split]
                self.assertFalse(verified_disjoint_handoff(pcm,rate,freqs,[3,4,5],[5,6,7],window))
                self.assertFalse(verified_disjoint_handoff(pcm,rate,freqs,[3,4,5,6],[5,6,7],window))
