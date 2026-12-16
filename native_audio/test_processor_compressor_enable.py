"""The multiband compressor has its own on/off checkbox, saved hot and kept apart from the values."""
import json
import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

if sys.platform != 'win32':
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from PySide6.QtWidgets import QApplication

import processor_preview as ui
from processor_preview_engine import DEFAULT_COMPRESSION, BlockProcessor


class CompressorEnable(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def test_checkbox_defaults_on_and_is_accessible(self):
        calls = []
        page = ui.MultibandPage(lambda: calls.append(1))
        self.assertTrue(page.is_enabled())
        self.assertEqual(page.enable.accessibleName(), 'Activar el compresor multibanda')
        page.enable.setChecked(False)
        self.assertEqual(calls, [1])
        self.assertFalse(page.is_enabled())
        page.load(DEFAULT_COMPRESSION, True)
        self.assertTrue(page.is_enabled())

    def test_state_is_saved_separately_and_old_files_mean_enabled(self):
        with TemporaryDirectory() as folder:
            store, ext = Path(folder) / 's.json', Path(folder) / 'x.json'
            store.write_text(json.dumps({'bands': [0, 0, 0, 0], 'gain': 0, 'protect': True}), encoding='utf-8')
            ext.write_text(json.dumps({'compressor': [[-20, 3], [-20, 3], [-20, 3], [-20, 3]]}), encoding='utf-8')
            self.assertTrue(ui.read_output_settings(store, ext)['compressor_enabled'])
            values = ui.read_output_settings(store, ext)['compressor']
            ui.write_compression(ext, values, False)
            settings = ui.read_output_settings(store, ext)
            self.assertFalse(settings['compressor_enabled'])
            self.assertEqual(settings['compressor'], values)  # thresholds and ratios kept
            ui.write_compression(ext, values, True)
            self.assertNotIn('compressor_enabled', json.loads(ext.read_text()))
            ui.write_ceiling(ext, -1.0, None, compressor=values, compressor_enabled=False)
            self.assertFalse(ui.read_output_settings(store, ext)['compressor_enabled'])

    def test_engine_uses_ratio_one_when_disabled(self):
        lib = Mock()
        engine = BlockProcessor.__new__(BlockProcessor)
        engine.lib, engine.handle, engine.rate = lib, object(), 48000
        engine._update_equalizer = lambda bands: None
        base = {'shape': ui.PREVIEW_START['shape'], 'bands': [0, 0, 0, 0], 'gain': 0,
                'compressor': ((-20.0, 4.0),) * 4}
        engine.update_settings(dict(base, compressor_enabled=False))
        ratios = [call.args[3] for call in lib.srb_mb_set_band.call_args_list]
        thresholds = [call.args[2] for call in lib.srb_mb_set_band.call_args_list]
        self.assertEqual(ratios, [1.0] * 4)
        self.assertEqual(thresholds, [-20.0] * 4)
        lib.srb_mb_set_band.reset_mock()
        engine.update_settings(dict(base))
        self.assertEqual([call.args[3] for call in lib.srb_mb_set_band.call_args_list], [4.0] * 4)


if __name__ == '__main__':
    unittest.main()
