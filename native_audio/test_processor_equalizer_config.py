"""Synthetic audio and Qt checks for the configurable equalizer."""
import textwrap
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QAccessible
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget, QTabWidget

import native_mixer
from processor_equalizer_ui import EqualizerSetup, equalizer_path, read_equalizer
from processor_preview import ProcessorDialog, PREVIEW_START, read_output_settings
from processor_preview_engine import BlockProcessor, DEFAULT_COMPRESSION, DEFAULT_EQ


class EqualizerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if os.name != 'nt':
            os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        cls.app = QApplication.instance() or QApplication([])
        cls.lib = native_mixer._lib
        if not getattr(cls.lib, 'srb_mb_set_equalizer', None):
            raise unittest.SkipTest('The native library lacks the configurable equalizer')

    def test_setup_count_and_per_band_ranges_keyboard(self):
        setup = EqualizerSetup(DEFAULT_EQ, 22049)
        self.addCleanup(setup.close)
        setup.show()
        self.app.processEvents()
        setup.count.setFocus()
        QTest.keyClick(setup.count, Qt.Key.Key_Up)
        self.app.processEvents()
        self.assertEqual(len(setup.fields), 5)
        frequency, low, high = setup.fields[4]
        for field, value, name in ((frequency, '950', 'frecuencia central'),
                                   (low, '-18', 'recorrido mínimo'), (high, '7', 'recorrido máximo')):
            field.setFocus()
            QTest.keyClick(field, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
            QTest.keyClicks(field, value)
            QTest.keyClick(field, Qt.Key.Key_Tab)
            self.assertIn(name, QAccessible.queryAccessibleInterface(field).text(QAccessible.Text.Name))
        if os.environ.get('SRB_EQ_CAPTURE'):
            self.assertTrue(setup.grab().save(os.environ['SRB_EQ_CAPTURE']))
        setup.accept_band_settings()
        self.assertEqual(setup.result_bands[-1], (950, -18.0, 7.0, 0.0))

    def test_switch_is_explicit_persistent_and_leaves_compression_and_legacy_untouched(self):
        with TemporaryDirectory() as folder:
            store, ext = Path(folder, 'eq-main.json'), Path(folder, 'extra.json')
            saved = {'bands': [4, 2, 0, -1], 'gain': 1, 'protect': True}
            store.write_text(json.dumps(saved), encoding='utf-8')
            ext.write_text('{"compressor":[[-22,4],[-16,2.5],[-18,2],[-20,2]]}', encoding='utf-8')
            before = read_output_settings(store, ext)
            seen = []
            dialog = ProcessorDialog(store, self.lib, ceiling_store=ext, on_live_change=seen.append)
            self.addCleanup(dialog.close)
            page = dialog.equalizer
            self.assertFalse(page.toggle.isChecked())
            self.assertNotIn('equalizer', dialog.settings())
            chosen = ((100, -8, 5, 0), (530, -6, 18, 0), (4250, -15, 10, 0))
            self.assertTrue(page.commit(False, chosen))
            page.redraw()
            self.assertEqual((page.gains[0].minimum(), page.gains[0].maximum()), (-8, 5))
            page.toggle.click()
            self.assertFalse(dialog.rows[0][1].isEnabled())
            page.gains[0].setValue(5)
            eq_on = read_output_settings(store, ext)
            self.assertEqual(eq_on['equalizer'][0], (100, -8.0, 5.0, 5.0))
            self.assertEqual(seen[-1]['compressor'], before['compressor'])
            reopened = ProcessorDialog(store, self.lib, ceiling_store=ext)
            self.addCleanup(reopened.close)
            self.assertEqual(reopened.equalizer.gains[0].value(), 5.0)
            page.toggle.click()
            self.assertTrue(dialog.rows[0][1].isEnabled())
            self.assertEqual(read_output_settings(store, ext), before)
            self.assertEqual(read_equalizer(equalizer_path(ext))[1][0][-1], 5.0)
            self.assertEqual(json.loads(store.read_text()), saved)

    def test_visible_and_accessible_tabs_name_the_actual_controls(self):
        text = (Path(__file__).resolve().parents[1] / 'main_app.py').read_text(encoding='utf-8')
        a = text.index('            processor_tabs = QTabWidget()')
        b = text.index('            audio_tabs.addTab(processor_tabs', a)
        with TemporaryDirectory() as folder:
            dialog = ProcessorDialog(Path(folder, 'cfg.json'), self.lib)
            self.addCleanup(dialog.close)
            page = QWidget()
            page.setAccessibleName('Ecualizador')
            page.setLayout(dialog.layout())
            scope = dict(globals(), equalizer_page=page, processor_dialog=dialog, agc_page=QWidget())
            exec(textwrap.dedent(text[a:b]), scope)
            tabs = scope['processor_tabs']
            self.addCleanup(tabs.close)
            tabs.resize(760, 690)
            tabs.show()
            self.app.processEvents()
            self.assertEqual([tabs.tabText(i) for i in range(tabs.count())], ['Ecualizador', 'Compresor multibanda', 'AGC'])
            self.assertEqual(QAccessible.queryAccessibleInterface(page).text(QAccessible.Text.Name), 'Ecualizador')
            self.assertTrue(dialog.rows[0][1].isVisible())
            self.assertFalse(dialog.equalizer.gain_scroll.isVisible())
            if os.environ.get('SRB_EQ_LEGACY_CAPTURE'):
                self.assertTrue(tabs.grab().save(os.environ['SRB_EQ_LEGACY_CAPTURE']))
            dialog.equalizer.toggle.click()
            self.app.processEvents()
            self.assertFalse(dialog.rows[0][1].isVisible())
            self.assertTrue(dialog.equalizer.gain_scroll.isVisible())
            if os.environ.get('SRB_EQ_ACTIVE_CAPTURE'):
                self.assertTrue(tabs.grab().save(os.environ['SRB_EQ_ACTIVE_CAPTURE']))
            dialog.equalizer.toggle.click()
            self.assertTrue(dialog.rows[0][1].isVisible())

    def test_narrowing_range_does_not_change_actual_gain(self):
        d = EqualizerSetup(((150, -10, 12, 8),), 22049)
        self.addCleanup(d.close)
        d.fields[0][2].setValue(3)
        d.accept_band_settings()
        self.assertFalse(hasattr(d, 'result_bands'))
        self.assertIn('no incluye su ganancia actual', d.status.text())

    def test_native_frequency_response_and_flat_neutrality(self):
        for rate in (44100, 48000):
            n = np.arange(rate, dtype=np.float64)
            stereo = np.repeat((.01 * np.sin(2 * np.pi * 1000 * n / rate)).astype(np.float32)[:, None], 2, axis=1)
            base = dict(PREVIEW_START, bands=(0,0,0,0), compressor=((0,1),)*4)
            measured = {}
            for gain in (-9, 0, 6):
                stage = BlockProcessor(self.lib, rate, dict(base, equalizer=((1000, -12, 12, gain),)))
                try:
                    stage.lib.srb_mb_set_drive(stage.handle, 0)
                    y = stage.process(stereo)
                    measured[gain] = np.linalg.norm(y[-rate//4:])
                    if gain == 0:
                        legacy_flat = BlockProcessor(self.lib, rate, base)
                        try:
                            legacy_flat.lib.srb_mb_set_drive(legacy_flat.handle, 0)
                            np.testing.assert_array_equal(y, legacy_flat.process(stereo))
                        finally:
                            legacy_flat.close()
                finally:
                    stage.close()
            for gain in (-9, 6):
                self.assertAlmostEqual(20*np.log10(measured[gain]/measured[0]), gain, places=4)
            many = tuple((int(center), -36, 36, float(12*(-1)**i))
                         for i, center in enumerate(np.geomspace(30, 15000, 31)))
            stage = BlockProcessor(self.lib, rate, dict(base, equalizer=many))
            try:
                self.assertTrue(np.isfinite(stage.process(stereo)).all())
            finally:
                stage.close()
