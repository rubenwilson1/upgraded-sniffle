import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

if sys.platform != 'win32':
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtWidgets import QApplication, QComboBox, QDialog, QPushButton, QWidget
from main_app import RadioAutomationMainWindow
from remote_pcm import PCM_FORMATS, MP3_FORMATS
from remote_users import RemoteUsers


class RemoteUsersPcmPickerTests(unittest.TestCase):
    def test_edit_does_not_rewrite_old_cap_or_already_selected_pcm(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as d:
            for initial, choice in ((256000, None), (1536000, None), (256000, 1536000)):
                with self.subTest(initial=initial, choice=choice):
                    file = Path(d) / 'users.json'
                    file.unlink(missing_ok=True)
                    store = RemoteUsers(str(file))
                    store.put('fixture', 'fixture-only', maximum=initial, create=True)
                    stub = QWidget()
                    stub._remote_users = lambda: store
                    stub.audio_engine = SimpleNamespace(remote_controller=SimpleNamespace(server=None))
                    observed = []

                    def run_dialog(dialog):
                        if dialog.windowTitle() == 'Editar usuario':
                            picker = dialog.findChild(QComboBox)
                            observed.append((picker.currentData(),
                                {picker.itemData(i) for i in range(picker.count())}))
                            if choice is not None:
                                picker.setCurrentIndex(picker.findData(choice))
                            return QDialog.Accepted
                        button = next(b for b in dialog.findChildren(QPushButton)
                                      if b.text() == 'Editar usuario')
                        button.click()
                        return QDialog.Rejected

                    with patch('main_app.QDialog.exec', run_dialog), patch('main_app.QMessageBox.warning') as warning:
                        RadioAutomationMainWindow._manage_remote_users(stub)
                    warning.assert_not_called()
                    self.assertEqual(observed, [(initial if initial in PCM_FORMATS else None,
                                                  set(PCM_FORMATS) | set(MP3_FORMATS))])
                    self.assertEqual(store.read()['fixture']['maximum'],
                                     initial if choice is None else choice)
