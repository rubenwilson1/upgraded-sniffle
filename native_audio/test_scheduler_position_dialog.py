"""Real planner Qt time editor, with no sound device, encoder or station."""
import ast
import json
import os
import subprocess
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

if sys.platform != 'win32':
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6 import QtWidgets as widgets
from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QAccessible, QKeySequence
from PySide6.QtTest import QTest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from timelist import cartesian_pairs, parse_two_digit_list

SOURCE = Path(__file__).resolve().parents[1] / 'main_app.py'


class PositionDialog(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = widgets.QApplication.instance() or widgets.QApplication([])

    def run_editor(self, own_rule, *, accept_child, accept_outer, mixed=False, immediate=False):
        events = [{'id': 'own', 'schedules': [own_rule]},
                  {'id': 'other1', 'schedules': [{'time': '18:00:00', 'days': [3], 'planner_position': 1}]},
                  {'id': 'other2', 'schedules': [{'time': '18:00:00', 'days': [3], 'planner_position': 2}]}]
        original = json.loads(json.dumps(own_rule))
        if mixed:
            events[0]['schedules'][0]['days'] = [3, 4]
        enabled, urgent, kind = widgets.QCheckBox(), widgets.QCheckBox(), widgets.QComboBox()
        enabled.setChecked(True)
        urgent.setChecked(immediate)
        kind.addItem('Normal')
        from planner_schedule_hours import INACTIVE_DRAFT, active as hour_active
        ns = {name: getattr(widgets, name) for name in dir(widgets) if name.startswith('Q')}
        ns.update(INACTIVE_DRAFT=INACTIVE_DRAFT,hour_active=hour_active)
        spoken = []
        ns.update(dict(Qt=Qt, QEvent=QEvent, Signal=Signal, QKeySequence=QKeySequence, json=json,
                       parse_two_digit_list=parse_two_digit_list, cartesian_pairs=cartesian_pairs,
                       enabled=enabled, immediate=urgent, kind=kind, event_id='own', old=events[0],
                       self=SimpleNamespace(audio_engine=SimpleNamespace(scheduled_events=events)),
                       settings_dialog=None, selected_schedules=[own_rule], selected_times=['18:00:00'],
                       selected_dates=[], selected_days=[3], refresh_schedule_buttons=lambda: None,
                       day_names='Lunes Martes Miércoles Jueves Viernes Sábado Domingo'.split(),
                       accessibility=SimpleNamespace(speak_player=lambda text, **_: spoken.append(text))))
        program = ast.parse(SOURCE.read_text(encoding='utf-8'))
        klass = next(n for n in program.body if isinstance(n, ast.ClassDef) and n.name == 'RadioScheduler')
        editor = next(n for n in klass.body if isinstance(n, ast.FunctionDef) and n.name == '_add_event_dialog')
        nodes = [n for n in program.body if isinstance(n, ast.ClassDef) and n.name in ('DeleteKeyList', 'MarkableList')]
        nodes += [n for n in editor.body if isinstance(n, ast.FunctionDef) and n.name in ('edit_times', 'position_context')]
        exec(compile(ast.Module(body=nodes, type_ignores=[]), str(SOURCE), 'exec'), ns)

        def drive(dialog):
            dialog.show()
            self.app.processEvents()
            box = dialog.findChild(widgets.QDialogButtonBox, options=Qt.FindDirectChildrenOnly)
            if dialog.windowTitle() == 'Editar horario':
                position = dialog.findChild(widgets.QSpinBox)
                self.assertEqual(position.isVisible(), not (mixed or immediate))
                if position.isVisible():
                    for _ in range(18):
                        if position.hasFocus():
                            break
                        QTest.keyClick(dialog.focusWidget() or dialog, Qt.Key.Key_Tab)
                    self.assertTrue(position.hasFocus(), 'Posición debe estar en el orden del tabulador')
                    accessible = QAccessible.queryAccessibleInterface(position)
                    self.assertIsNotNone(accessible)
                    self.assertEqual(accessible.role(), QAccessible.Role.SpinBox)
                    self.assertIn('Posición', accessible.text(QAccessible.Text.Name))
                    QTest.keyClick(position, Qt.Key.Key_Up)
                    self.assertEqual(position.value(), 1)
                    self.assertIn('Se guardará la 3', accessible.text(QAccessible.Text.Description))
                    if os.environ.get('SRB_POSITION_CAPTURE'):
                        dialog.grab().save(os.environ['SRB_POSITION_CAPTURE'])
                box.button(box.StandardButton.Ok if accept_child else box.StandardButton.Cancel).click()
            else:
                button = next(btn for btn in dialog.findChildren(widgets.QPushButton) if btn.text() == 'Editar horario')
                button.click()
                box.button(box.StandardButton.Ok if accept_outer else box.StandardButton.Cancel).click()
            return dialog.result()

        with patch.object(widgets.QDialog, 'exec', drive):
            ns['edit_times']()
        self.assertEqual(events[1]['schedules'][0]['planner_position'], 1)
        self.assertEqual(events[2]['schedules'][0]['planner_position'], 2)
        self.assertEqual(own_rule.get('planner_position'), original.get('planner_position'))
        return json.loads(json.dumps(ns['selected_schedules']))[0], spoken

    def test_saves_forward_slot_and_keeps_other_reservations(self):
        rule, spoken = self.run_editor({'time': '18:00:00', 'days': [3]}, accept_child=True, accept_outer=True)
        self.assertEqual(rule['planner_position'], 3)
        self.assertTrue(any('Posición 3' in line for line in spoken))

    def test_cancel_preserves_legacy_profile(self):
        rule = {'time': '18:00:00', 'days': [3]}
        for child, outer in ((True, False), (False, True)):
            result, _ = self.run_editor(rule.copy(), accept_child=child, accept_outer=outer)
            self.assertEqual(result, rule)

    def test_hidden_for_mixed_days_or_immediate(self):
        for args in (dict(mixed=True), dict(immediate=True)):
            result, _ = self.run_editor({'time': '18:00:00', 'days': [3]}, accept_child=True, accept_outer=True, **args)
            self.assertNotIn('planner_position', result)


    @unittest.skipUnless(sys.platform=='win32','Windows native scheduler build')
    def test_hours_can_be_paused_without_removing_them(self):
        root=SOURCE.parent
        run=subprocess.run([sys.executable,'-u',str(root/'packaging/diagnostics/planner-hours-ui.py')],
                           cwd=root,capture_output=True,text=True,errors='replace',timeout=40)
        print(run.stdout,flush=True)
        self.assertEqual(run.returncode,0,run.stdout+run.stderr)
        self.assertIn('PASS horas Planificador:',run.stdout)
