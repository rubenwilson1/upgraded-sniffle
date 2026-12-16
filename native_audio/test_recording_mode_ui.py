import ast
import os
from pathlib import Path
from types import SimpleNamespace
import sys
import unittest

if sys.platform != 'win32':
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtWidgets import QApplication, QCheckBox, QFormLayout, QLabel, QWidget


class RecordingModeUiTests(unittest.TestCase):
    def test_separate_processing_checkboxes_and_legacy_migration(self):
        app = QApplication.instance() or QApplication([])
        self.assertIsNotNone(app)
        source = Path(__file__).resolve().parents[1] / 'main_app.py'
        src = source.read_text(encoding='utf-8')
        tree = ast.parse(src)
        lines = src.splitlines()
        def begins(node, prefix):
            return lines[node.lineno - 1].strip().startswith(prefix)
        def code(nodes):
            return compile(ast.Module(body=nodes, type_ignores=[]), str(source), 'exec')
        dlg = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'AudioSettingsDialog')
        init = next(n for n in dlg.body if isinstance(n, ast.FunctionDef) and n.name == '__init__')
        first = next(i for i,n in enumerate(init.body) if begins(n, 'self.chk_rec_vst = QCheckBox('))
        end = next(i for i,n in enumerate(init.body[first:], first) if begins(n, 'l_rec.addRow(self.chk_split)'))
        make = code(init.body[first:end])
        save = next(n for n in dlg.body if isinstance(n, ast.FunctionDef) and n.name == 'save_settings')
        flag_prefix = 'audio_engine.recorder.processed = audio_engine.recorder.use_vst = '
        save_flags = code([next(n for n in save.body if begins(n, flag_prefix))])
        cm = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'ConfigManager')
        load = next(n for n in cm.body if isinstance(n, ast.FunctionDef) and n.name == 'load')
        load_flags = code([next(n for n in load.body if begins(n, flag_prefix))])
        for old, enabled in [({}, True), ({'processed':False, 'use_vst':False}, False),
            ({'processed':False, 'use_vst':True}, False), ({'processed':True, 'use_vst':False}, False),
            ({'processed':True, 'use_vst':True}, True)]:
            with self.subTest(old=old):
                settings = SimpleNamespace()
                engine = SimpleNamespace(recorder=settings)
                exec(load_flags, dict(audio_engine=engine, rec=old))
                self.assertEqual((settings.processed, settings.use_vst), (enabled, enabled))
                pane = QWidget()
                form = QFormLayout(pane)
                ui = SimpleNamespace()
                ns = dict(self=ui, l_rec=form, rec=settings, QCheckBox=QCheckBox,
                          QLabel=QLabel, audio_engine=engine)
                exec(make, ns)
                self.assertEqual(ui.chk_rec_vst.isChecked(), enabled)
                self.assertEqual(ui.chk_rec_agc.accessibleName(), 'Grabar con AGC')
                self.assertFalse(ui.chk_rec_agc.isChecked())
                ui.chk_rec_agc.setChecked(True)
                self.assertIn('no cambia la casilla del AGC', ui.chk_rec_vst.accessibleDescription())
                for value in (True, False):
                    ui.chk_rec_vst.setChecked(value)
                    exec(save_flags, ns)
                    self.assertEqual((settings.processed, settings.use_vst), (value, value))
                    self.assertTrue(ui.chk_rec_agc.isChecked())
                if os.environ.get('SRB_RECORDING_PREVIEW'):
                    pane.resize(470, 95)
                    pane.show()
                    app.processEvents()
                    pane.grab().save(os.environ['SRB_RECORDING_PREVIEW'])
                pane.close()
