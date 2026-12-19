"""Exercise the actual encoder dialog using an isolated profile and no network."""
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import Mock, patch

if sys.platform != 'win32':
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')


class EncoderProcessingDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        import threading
        path = tempfile.TemporaryDirectory()
        self.addCleanup(path.cleanup)
        self.root = Path(path.name)
        with patch.dict(os.environ, {'SRB_PROFILE_DIR': str(self.root)}):
            import stream_encoder as module
        self.qt, self.qtest, self.module = Qt, QTest, module
        self.file = self.root / 'encoders_config.json'
        self.server_file = self.root / 'server_config.json'
        self.server_file.write_text('{"untouched":true}', encoding='utf-8')
        self.encoder = module.Encoder(name='Estudio de prueba', password='', processed=True,
                                     procesor=False, agc=False, auto_connect=False)
        self.encoder.is_connected = True
        self.encoder.disconnect = Mock()
        self.other = module.Encoder(name='Salida testigo', password='')
        self.other.is_connected = True
        self.other.disconnect = Mock()
        self.manager = SimpleNamespace(encoders=[self.encoder,self.other], _save_lock=threading.RLock(),
                                       start_auto_connect=Mock(), wake_auto_connect=Mock())
        self.manager.save = lambda **kwargs: module.EncoderManager.save(self.manager,str(self.file),**kwargs)
        self.assertTrue(self.manager.save())
        self.integrated = SimpleNamespace(apply_config_to_encoder=Mock(side_effect=PermissionError('destino servidor ocupado')),
                                          stop_for_encoder=Mock())
        self.dialog = module.EncoderEditDialog(self.encoder)
        self.addCleanup(self.dialog.close)
        self.addCleanup(self.dialog.deleteLater)
        self.dialog.show()

    def switch_to_agc_procesor(self):
        self.qtest.keyClick(self.dialog.chk_procesor, self.qt.Key_Space)
        self.qtest.keyClick(self.dialog.chk_agc, self.qt.Key_Space)
        self.assertFalse(self.dialog.chk_processed.isChecked())
        self.assertTrue(self.dialog.chk_procesor.isChecked())
        self.assertTrue(self.dialog.chk_agc.isChecked())

    def apply(self):
        import sys
        fake_server = SimpleNamespace(integrated_server=self.integrated)
        with patch.object(self.module,'encoder_manager',self.manager), patch.dict(sys.modules,{'server':fake_server}):
            return self.dialog.apply_to_encoder(self.encoder)

    def assert_neither_output_restarted(self):
        self.encoder.disconnect.assert_not_called()
        self.other.disconnect.assert_not_called()
        self.manager.start_auto_connect.assert_not_called()
        self.manager.wake_auto_connect.assert_not_called()
        self.integrated.apply_config_to_encoder.assert_not_called()
        self.integrated.stop_for_encoder.assert_not_called()
        self.assertEqual(self.server_file.read_bytes(),b'{"untouched":true}')

    def test_keyboard_migrates_from_vst_and_persists_without_restart_or_server_write(self):
        self.switch_to_agc_procesor()
        self.assertTrue(self.apply())
        self.assert_neither_output_restarted()
        self.assertEqual((self.encoder.processed,self.encoder.procesor,self.encoder.agc),(False,True,True))
        saved = json.loads(self.file.read_text(encoding='utf-8'))[0]
        restored = self.module.Encoder.from_dict(saved)
        reopened = self.module.EncoderEditDialog(restored)
        self.addCleanup(reopened.deleteLater)
        self.assertEqual((reopened.chk_processed.isChecked(),reopened.chk_procesor.isChecked(),
                          reopened.chk_agc.isChecked()),(False,True,True))

    def test_access_denied_does_not_apply_unsaved_processing_or_restart_outputs(self):
        self.switch_to_agc_procesor()
        before = self.file.read_bytes()
        with patch.object(os,'replace',side_effect=PermissionError('destino encoder ocupado')),self.assertLogs(level='ERROR'):
            self.assertFalse(self.apply())
        self.assertEqual(self.file.read_bytes(),before)
        self.assertEqual((self.encoder.processed,self.encoder.procesor,self.encoder.agc),(True,False,False))
        self.assert_neither_output_restarted()
        self.assertEqual(list(self.root.glob('*.tmp')),[])
