import ast
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QAccessible
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QCheckBox, QDoubleSpinBox, QFormLayout, QLabel, QPushButton, QWidget

from agc import AgcProcessor, read_agc_settings, response_path


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'main_app.py'
TEXT = SOURCE.read_text(encoding='utf-8')


class AgcLevelTargetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if sys.platform != 'win32':
            os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        cls.app = QApplication.instance() or QApplication([])
        bus = next(node for node in ast.parse(TEXT).body
                   if isinstance(node, ast.ClassDef) and node.name == 'BroadcastMasterBus')
        methods = [method for method in bus.body if isinstance(method, ast.FunctionDef)
                   and method.name in ('_agc_save', '_agc_live_update')]
        scope = {'json': json}
        exec(compile(ast.Module(body=methods, type_ignores=[]), str(SOURCE), 'exec'), scope)
        cls.save = staticmethod(scope['_agc_save'])
        cls.live = staticmethod(scope['_agc_live_update'])

    def test_keyboard_accessible_save_and_reopen_at_zero(self):
        with tempfile.TemporaryDirectory() as folder:
            store = Path(folder, 'agc.json')
            legacy = {'enabled': True, 'target_db': -6.0, 'max_boost_db': 8.0}
            store.write_text(json.dumps(legacy), encoding='utf-8')
            response_path(store).write_text('{"response_seconds":8.0}', encoding='utf-8')
            bus = SimpleNamespace(_agc_store=lambda: store, _agc_live_settings=None)
            bus._agc_live_update = lambda settings: self.live(bus, settings)
            parent = SimpleNamespace(audio_engine=SimpleNamespace(master_bus=bus), _agc_store=lambda: store,
                                     _agc_live_update=bus._agc_live_update,
                                     _agc_save=lambda settings: self.save(bus, settings))
            import textwrap
            begin = TEXT.index('            from agc import (read_agc_settings, AGC_START, TARGET_MIN')
            end = TEXT.index('            agc_form.addRow(agc_status)', begin) + len('            agc_form.addRow(agc_status)')

            def open_agc():
                bus._agc_live_settings = None
                state = dict(globals(), parent=parent)
                exec(compile(textwrap.dedent(TEXT[begin:end]), str(SOURCE), 'exec'), state)
                state['agc_page'].show()
                self.app.processEvents()
                self.addCleanup(state['agc_page'].close)
                return state

            state = open_agc()
            target = state['agc_target']
            target.setFocus()
            for _ in range(12):
                QTest.keyClick(target, Qt.Key.Key_Up)
            self.assertEqual(target.value(), 0.0)
            self.assertEqual(target.text(), '0.0 dB')
            QTest.keyClick(target, Qt.Key.Key_Up)
            self.assertEqual(target.value(), 0.0)
            control = QAccessible.queryAccessibleInterface(target)
            self.assertEqual(control.role(), QAccessible.Role.SpinBox)
            self.assertIn('Nivel objetivo del AGC', control.text(QAccessible.Text.Name))
            self.assertEqual(control.valueInterface().currentValue(), 0.0)
            self.assertEqual(control.valueInterface().maximumValue(), 0.0)
            state['agc_save'].setFocus()
            QTest.keyClick(state['agc_save'], Qt.Key.Key_Space)
            self.assertEqual(state['agc_status'].text(), 'Ajustes de AGC guardados.')
            self.assertEqual(json.loads(store.read_text(encoding='utf-8')), legacy)
            self.assertEqual(read_agc_settings(store), dict(legacy, target_db=0.0, response_seconds=8.0))
            self.assertEqual(open_agc()['agc_target'].value(), 0.0)
            self.assertTrue(self.save(bus, {'target_db': -6.0}))
            self.assertNotIn('target_db', json.loads(response_path(store).read_text(encoding='utf-8')))
            self.assertEqual(read_agc_settings(store)['target_db'], -6.0)

    def test_zero_target_does_not_raise_peak_ceiling(self):
        agc = AgcProcessor(48000, {'target_db': 0.0, 'max_boost_db': 24.0})
        full_scale = np.ones((4800, 2), dtype=np.float32)
        out = agc.process(full_scale)
        self.assertLessEqual(float(np.max(np.abs(out))), 10**(-1.0 / 20.0) + 1e-6)
