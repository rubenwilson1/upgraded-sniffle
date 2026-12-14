import os
import sys
import unittest

if sys.platform != "win32":
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication

from remote_audio import RemoteAudioRouter
from remote_dialog import RemoteReceptionDialog
from remote_pcm import PCM_FORMATS, MP3_FORMATS


class RemotePcmFormatPickerTests(unittest.TestCase):
    def test_pcm_only_choices_preserve_existing_and_require_explicit_migration(self):
        app = QApplication.instance() or QApplication([])
        router = RemoteAudioRouter()
        router.receivers[0].bitrate = 128000
        router.receivers[1].bitrate = 1536000
        dialog = RemoteReceptionDialog(router, ())
        self.assertEqual([dialog.bitrate.itemData(i) for i in range(dialog.bitrate.count())],
                         list(PCM_FORMATS) + list(MP3_FORMATS))
        self.assertFalse(hasattr(dialog, "buffer_ms"))
        self.assertEqual(dialog.bitrate.currentIndex(), -1)
        dialog.slot.setCurrentIndex(1)
        self.assertEqual(dialog.drafts['receivers'][0]['bitrate'], 128000)
        self.assertEqual(dialog.bitrate.currentData(), 1536000)
        dialog.slot.setCurrentIndex(0)
        self.assertEqual(dialog.bitrate.currentIndex(), -1)
        dialog.bitrate.setCurrentIndex(0)
        expected = dialog.bitrate.currentData()
        dialog.accept()
        self.assertEqual(dialog.drafts['receivers'][0]['bitrate'], expected)
        self.assertEqual(dialog.drafts['receivers'][1]['bitrate'], 1536000)
        self.assertEqual(router.receivers[0].bitrate, 128000)
        dialog.close()
