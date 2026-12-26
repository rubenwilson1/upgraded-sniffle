"""PCM release uses the clock, not a timed wait's early return."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from player import _wait_for_pcm_entry


class PCMDeadlineTests(unittest.TestCase):
    def setUp(self):
        self.cancel = SimpleNamespace(wait=Mock(), is_set=Mock(return_value=False))

    def test_short_wait_retries_before_releasing(self):
        self.cancel.wait.return_value = False
        clock = Mock(side_effect=(100., 100.091, 100.1))
        self.assertFalse(_wait_for_pcm_entry(self.cancel, 100.1, clock))
        self.assertEqual(self.cancel.wait.call_count, 2)
        waits = [x.args[0] for x in self.cancel.wait.call_args_list]
        self.assertAlmostEqual(waits[0], .100)
        self.assertAlmostEqual(waits[1], .009)

    def test_cancel_after_early_wait(self):
        self.cancel.wait.side_effect = (False, True)
        clock = Mock(side_effect=(100., 100.091))
        self.assertTrue(_wait_for_pcm_entry(self.cancel, 100.1, clock))
        self.assertEqual(self.cancel.wait.call_count, 2)

    def test_overdue_is_immediate_and_honors_cancel(self):
        clock = Mock(return_value=100.1)
        self.assertFalse(_wait_for_pcm_entry(self.cancel, 100., clock))
        self.cancel.is_set.return_value = True
        self.assertTrue(_wait_for_pcm_entry(self.cancel, 100., clock))
        self.cancel.wait.assert_not_called()

    def test_sub_millisecond_remainder_has_a_bounded_wait(self):
        self.cancel.wait.return_value = False
        clock = Mock(side_effect=(100., 100.001))
        self.assertFalse(_wait_for_pcm_entry(self.cancel, 100.0003, clock))
        self.cancel.wait.assert_called_once_with(.001)
