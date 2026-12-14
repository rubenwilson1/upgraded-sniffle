"""Cache entries survive until the intended unchanged local file is opened."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
import player


class PreloadedAudioHandoff(unittest.TestCase):
    def test_matching_file_consumes_cache_without_second_open(self):
        with TemporaryDirectory() as root:
            path = Path(root, 'planned.wav')
            path.write_bytes(b'diagnostic placeholder')
            st = path.stat()
            expected = np.zeros((16, 2), dtype=np.float32)
            data = ((str(path.resolve()), st.st_mtime_ns, st.st_size), expected, 44100)
            with patch.object(player, '_preload_cache', data), patch.object(player.sf, 'read') as read:
                actual, rate = player.read_audio_file(str(path))
                self.assertIs(actual, expected)
                self.assertEqual(rate, 44100)
                self.assertIsNone(player._preload_cache)
                read.assert_not_called()

    def test_changed_file_cannot_use_stale_pcm(self):
        with TemporaryDirectory() as root:
            path = Path(root, 'planned.wav')
            path.write_bytes(b'old')
            st = path.stat()
            data = ((str(path.resolve()), st.st_mtime_ns, st.st_size), np.zeros((16, 2)), 44100)
            path.write_bytes(b'replaced audio')
            with patch.object(player, '_preload_cache', data), patch.object(player.sf, 'read', return_value=('new', 48000)) as read:
                self.assertEqual(player.read_audio_file(os.fspath(path)), ('new', 48000))
                read.assert_called_once()
