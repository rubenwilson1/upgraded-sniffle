from types import SimpleNamespace
from unittest import TestCase, mock

import audio_thread_priority as ap


class AudioWorkerPriority(TestCase):
    def test_toggles_only_on_edges_and_reverts_in_same_scope(self):
        flag = [False]
        api = mock.Mock()
        with mock.patch.object(ap, 'sys', SimpleNamespace(platform='win32')), \
             mock.patch.object(ap, 'enter_audio_mmcss', return_value=(api, 39)) as enter:
            with ap.AudioThreadPriority(lambda: flag[0]) as priority:
                self.assertEqual(priority.status, 0)
                flag[0] = True
                priority.sync(); priority.sync()
                self.assertEqual(priority.status, 1)
                enter.assert_called_once()
                flag[0] = False
                priority.sync(); priority.sync()
                api.AvRevertMmThreadCharacteristics.assert_called_once_with(39)
                flag[0] = True
                priority.sync()
                self.assertEqual(enter.call_count, 2)
            self.assertEqual(priority.status, 0)
            self.assertEqual(api.AvRevertMmThreadCharacteristics.call_count, 2)

    def test_unavailable_mmcss_is_not_retried_per_audio_block(self):
        with mock.patch.object(ap, 'sys', SimpleNamespace(platform='win32')), \
             mock.patch.object(ap, 'enter_audio_mmcss', return_value=None) as enter:
            with ap.AudioThreadPriority(lambda: True) as priority:
                for _ in range(100): priority.sync()
                self.assertEqual(priority.status, 2)
                enter.assert_called_once()

    def test_no_registration_outside_windows(self):
        with mock.patch.object(ap, 'sys', SimpleNamespace(platform='linux')), \
             mock.patch.object(ap, 'enter_audio_mmcss') as enter:
            with ap.AudioThreadPriority(lambda: True) as priority:
                self.assertEqual(priority.status, 0)
                enter.assert_not_called()
