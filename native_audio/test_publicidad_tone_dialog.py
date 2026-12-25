"""Real Qt tone-rule editor without starting detectors, audio or encoders."""
import ast
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

if sys.platform != 'win32':
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6 import QtWidgets as widgets
from PySide6.QtCore import Qt
from PySide6.QtGui import QAccessible
from PySide6.QtTest import QTest

SOURCE = Path(__file__).resolve().parents[1] / 'main_app.py'


class TonePublicidadDialog(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = widgets.QApplication.instance() or widgets.QApplication([])

    def editor(self):
        tree = ast.parse(SOURCE.read_text(encoding='utf-8'))
        method = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == '_tone_detector_dialog')
        count = next(n for n in tree.body if isinstance(n, ast.Assign) and
                     any(isinstance(t, ast.Name) and t.id == 'INPUT_COUNT' for t in n.targets))
        names = {name: getattr(widgets, name) for name in dir(widgets) if name.startswith('Q')}
        exec(compile(ast.Module(body=[count, method], type_ignores=[]), str(SOURCE), 'exec'), names)
        return names['_tone_detector_dialog']

    def test_action_is_selectable_and_persists_for_line_and_remote_detectors(self):
        parent = widgets.QDialog()
        parent.line_tone_settings = {}
        editor = self.editor()
        for target in (1, 10, 'remote:0'):
            for editing in (False, True):
                def drive(dialog):
                    dialog.show()
                    self.app.processEvents()
                    box = dialog.findChild(widgets.QDialogButtonBox, options=Qt.FindDirectChildrenOnly)
                    if dialog.windowTitle() == 'Secuencia y acción':
                        action = next(c for c in dialog.findChildren(widgets.QComboBox) if c.accessibleName() == 'Acción:')
                        accessible = QAccessible.queryAccessibleInterface(action)
                        self.assertIn('Acción al detectar', accessible.text(QAccessible.Text.Description))
                        if not editing:
                            self.assertEqual(dialog.findChild(widgets.QSpinBox).maximum(), 10)
                            code = next(f for f in dialog.findChildren(widgets.QLineEdit) if f.accessibleName() == 'Secuencia:')
                            code.setText('17')
                            action.setFocus()
                            QTest.keyClick(action, Qt.Key.Key_Down)
                        self.assertEqual(action.currentText(), 'Reproducir publicidad')
                        self.assertFalse(dialog.findChild(widgets.QSpinBox).isEnabled())
                        if not editing and target == 1 and os.environ.get('SRB_TONE_CAPTURE'):
                            self.app.processEvents()
                            dialog.grab().save(os.environ['SRB_TONE_CAPTURE'])
                    else:
                        label = 'Editar secuencia' if editing else 'Añadir secuencia'
                        if editing:
                            dialog.findChild(widgets.QListWidget).setCurrentRow(0)
                        next(b for b in dialog.findChildren(widgets.QPushButton) if b.text() == label).click()
                    box.button(box.StandardButton.Ok).click()
                    return dialog.result()
                with patch.object(widgets.QDialog, 'exec', drive):
                    editor(SimpleNamespace(), target, parent)
                self.assertEqual(parent.line_tone_settings[str(target)]['rules'][0]['action'], 'Reproducir publicidad')
