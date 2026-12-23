import json
import os
import sys
import unittest

if sys.platform != "win32":
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialogButtonBox

from remote_audio import RemoteAudioRouter
from remote_dialog import RemoteReceptionDialog
from remote_mp3 import FIXED_MP3_FORMATS, LEGACY_MP3_FORMATS


class RemotePcmFormatPickerTests(unittest.TestCase):
    def test_mp3_only_choices_preserve_existing_and_require_explicit_migration(self):
        app = QApplication.instance() or QApplication([])
        router = RemoteAudioRouter()
        raw = {"receivers": [{"bitrate": 128000}, {"bitrate": 1536000}, {"bitrate": 2001282}]}
        router.load_config(raw)
        self.assertEqual([v['bitrate'] for v in router.export_config()['receivers'][:3]],
                         [128000, 1536000, 2001282])
        dialog = RemoteReceptionDialog(router, ())
        self.assertEqual([dialog.bitrate.itemData(i) for i in range(dialog.bitrate.count())],
                         sorted({value[2] for value in FIXED_MP3_FORMATS.values()}))
        self.assertFalse(hasattr(dialog, "buffer_ms"))
        self.assertEqual(dialog.bitrate.currentIndex(), -1)
        dialog.slot.setCurrentIndex(1)
        self.assertEqual(dialog.drafts['receivers'][0]['bitrate'], 128000)
        self.assertIsNone(dialog.bitrate.currentData())
        self.assertIn("estaba configurada en PCM", dialog.bitrate.accessibleDescription())
        dialog.slot.setCurrentIndex(2)
        self.assertIsNone(dialog.bitrate.currentData())
        self.assertEqual(dialog.channel.currentData(), 2)
        self.assertIsNone(dialog.selected_mp3_code())
        self.assertIn('Perfil MP3 anterior',dialog.bitrate.accessibleDescription())
        dialog.slot.setCurrentIndex(0)
        self.assertEqual(dialog.bitrate.currentIndex(), -1)
        dialog.bitrate.setCurrentIndex(0)
        dialog.save_slot()
        self.assertEqual(dialog.drafts['receivers'][0]['bitrate'],128000)
        dialog.channel.setCurrentIndex(0)
        expected = dialog.selected_mp3_code()
        self.assertEqual(dialog.bitrate.currentText(),'MP3 32 kbps')
        dialog.channel.setCurrentIndex(1)
        self.assertEqual(dialog.bitrate.currentText(),'MP3 32 kbps')
        dialog.channel.setCurrentIndex(0)
        dialog.accept()
        self.assertEqual(dialog.drafts['receivers'][0]['bitrate'], expected)
        self.assertEqual(dialog.drafts['receivers'][1]['bitrate'], 1536000)
        self.assertEqual(dialog.drafts['receivers'][2]['bitrate'], 2001282)
        self.assertEqual(router.receivers[0].bitrate, 128000)
        self.assertEqual(router.receivers[1].bitrate, 1536000)
        dialog.close()

    def test_saved_legacy_formats_survive_other_edits_an_explicit_choice_migrates_only_one(self):
        app = QApplication.instance() or QApplication([])
        router = RemoteAudioRouter()
        codes = [2000081, 2000162, 2000241, 2001442, 2001282]
        self.assertTrue(set(codes) <= LEGACY_MP3_FORMATS.keys())
        router.load_config({'receivers': [{'bitrate': code} for code in codes]})
        dialog = RemoteReceptionDialog(router, ())
        for index, original in enumerate(codes):
            dialog.slot.setCurrentIndex(index)
            dialog.name.setText(f'Recepción {index}')
            self.assertIsNone(dialog.bitrate.currentData())
            self.assertFalse(dialog.channel.isEnabled())
            self.assertIn('(guardado)', dialog.bitrate.currentText())
            self.assertIn('conserva su formato', dialog.bitrate.accessibleDescription())
            self.assertNotIn('Hz', dialog.bitrate.accessibleDescription())
            dialog.save_slot()
            self.assertEqual(dialog.drafts['receivers'][index]['bitrate'], original)
        dialog.bitrate.setCurrentIndex(dialog.bitrate.findData(128000))
        self.assertTrue(dialog.channel.isEnabled())
        dialog.accept()
        self.assertEqual([r['bitrate'] for r in dialog.drafts['receivers'][:len(codes)]], codes[:-1]+[2101282])
        self.assertEqual([r.bitrate for r in router.receivers[:len(codes)]], codes)
        dialog.close()

    def test_keyboard_explicit_transition_cancel_and_reopen(self):
        app = QApplication.instance() or QApplication([])
        router = RemoteAudioRouter()
        router.load_config({'receivers': [{'bitrate': 2000081, 'name': 'Anterior', 'mode': 'direct'}]})

        def choose_by_keyboard(dialog):
            dialog.show()
            dialog.bitrate.setFocus()
            app.processEvents()
            self.assertTrue(dialog.bitrate.hasFocus())
            self.assertTrue(dialog.bitrate.isEnabled())
            self.assertFalse(dialog.channel.isEnabled())
            QTest.keyClick(dialog.bitrate, Qt.Key_Down)
            self.assertTrue(dialog.channel.isEnabled())
            QTest.keyClick(dialog.bitrate, Qt.Key_Tab)
            self.assertTrue(dialog.channel.hasFocus())
            QTest.keyClick(dialog.channel, Qt.Key_Down)
            self.assertEqual(dialog.selected_mp3_code(), 2100322)

        dialog = RemoteReceptionDialog(router, ())
        choose_by_keyboard(dialog)
        QTest.keyClick(dialog.channel, Qt.Key_Escape)
        self.assertFalse(dialog.isVisible())
        self.assertEqual(router.export_config()['receivers'][0]['bitrate'], 2000081)
        serialized = json.dumps(router.export_config())
        restored = RemoteAudioRouter()
        restored.load_config(json.loads(serialized))
        dialog = RemoteReceptionDialog(restored, ())
        self.assertEqual(dialog.bitrate.currentText(), 'MP3 8 kbps (guardado)')
        choose_by_keyboard(dialog)
        save = dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save)
        if save is None:
            save = dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok)
        save.setFocus()
        QTest.keyClick(save, Qt.Key_Space)
        self.assertEqual(dialog.drafts['receivers'][0]['bitrate'], 2100322)
        self.assertEqual(restored.export_config()['receivers'][0]['bitrate'], 2000081)

    def test_all_wire_ids_and_frequencies_round_trip(self):
        app = QApplication.instance() or QApplication([])
        router = RemoteAudioRouter()
        first = next(iter(FIXED_MP3_FORMATS))
        router.load_config({'receivers':[{'bitrate':first}]})
        dialog = RemoteReceptionDialog(router, ())
        self.assertEqual(dialog.channel.count(),2)
        self.assertEqual(dialog.bitrate.count(),14)
        self.assertEqual(dialog.bitrate.accessibleName(), "Bitrate MP3")
        for code,(rate,channels,bitrate) in FIXED_MP3_FORMATS.items():
            dialog.drafts['receivers'][0]['bitrate']=code
            dialog.load_slot()
            self.assertEqual(dialog.selected_mp3_code(),code)
            self.assertEqual(dialog.channel.currentData(),channels)
            self.assertEqual(dialog.bitrate.currentData(),bitrate)
            self.assertEqual(rate,44100)
            self.assertEqual(dialog.bitrate.currentText(),f'MP3 {bitrate//1000} kbps')
            dialog.save_slot()
            self.assertEqual(dialog.drafts['receivers'][0]['bitrate'],code)
        dialog.close()
