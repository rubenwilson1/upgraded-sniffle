import unittest
from unittest.mock import Mock, patch

import audio_thread_priority as priority


class AudioThreadPriorityTest(unittest.TestCase):
    def test_toggle_while_worker_is_alive_then_revert_on_exit(self):
        pref = Mock(return_value=False)
        api = Mock()
        with patch.object(priority.sys, 'platform', 'win32'), patch.object(
                priority, '_enter_audio_mmcss', side_effect=[(api, 11), (api, 22)]) as start:
            with priority.AudioThreadPriority(pref) as worker:
                self.assertFalse(worker.sync())
                pref.return_value = True
                self.assertTrue(worker.sync())
                self.assertTrue(worker.sync())
                start.assert_called_once()
                pref.return_value = False
                self.assertFalse(worker.sync())
                api.AvRevertMmThreadCharacteristics.assert_called_once_with(11)
                pref.return_value = True
                self.assertTrue(worker.sync())
            self.assertEqual(start.call_count, 2)
            self.assertEqual([c.args for c in api.AvRevertMmThreadCharacteristics.call_args_list], [(11,), (22,)])

    def test_registration_refused_is_not_retried_each_block(self):
        with patch.object(priority.sys, 'platform', 'win32'), patch.object(priority, '_enter_audio_mmcss', return_value=None) as start:
            with priority.AudioThreadPriority(lambda: True) as worker:
                self.assertFalse(worker.sync())
                self.assertFalse(worker.sync())
            start.assert_called_once()

    def test_non_windows_never_requests_priority(self):
        pref = Mock(return_value=True)
        with patch.object(priority.sys, 'platform', 'linux'), patch.object(priority, '_enter_audio_mmcss') as start:
            with priority.AudioThreadPriority(pref) as worker:
                self.assertFalse(worker.sync())
            pref.assert_not_called()
            start.assert_not_called()
