from pathlib import Path
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'packaging'/'diagnostics'))
from pcm_handoff_fit import handoff_fit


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
