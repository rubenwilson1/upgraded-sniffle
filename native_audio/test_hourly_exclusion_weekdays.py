"""Exercise the real hourly exclusions dialogs without loading the audio application."""
import ast
import copy
import json
import os
import sys
from pathlib import Path
import unittest
from unittest.mock import patch

if sys.platform != 'win32':
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6 import QtCore, QtGui, QtTest, QtWidgets
from native_scheduler import rules_match
from programme_exclusions import DateExclusionFields, describe_exclusion_dates
from timelist import parse_two_digit_list, cartesian_pairs


class HourlyExclusionWeekdayTests(unittest.TestCase):
    def setUp(self):
        self.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        src = Path(__file__).resolve().parents[1] / 'main_app.py'
        tree = ast.parse(src.read_text(encoding='utf-8'))
        names = ('DeleteKeyList', 'MarkableList', 'AudioSettingsDialog')
        nodes = [node for node in tree.body if isinstance(node, ast.ClassDef) and node.name in names]
        nodes[-1].body[:] = [n for n in nodes[-1].body if isinstance(n, ast.FunctionDef) and n.name == '_manage_time_exclusions']
        scope = {name: getattr(module, name) for module in (QtWidgets, QtCore, QtGui)
                 for name in dir(module) if name.startswith('Q') or name in ('Qt', 'Signal')}
        scope.update(json=json, parse_two_digit_list=parse_two_digit_list,
                     cartesian_pairs=cartesian_pairs, DateExclusionFields=DateExclusionFields,
                     describe_exclusion_dates=describe_exclusion_dates,
                     accessibility=type('Speech', (), {'speak_player': staticmethod(lambda *a, **k: None)}))
        exec(compile(ast.Module(body=nodes, type_ignores=[]), str(src), 'exec'), scope)
        self.dialog = scope['AudioSettingsDialog']()
        self.dialog.auto_minutes = [0, 15]
        self.addCleanup(self.dialog.close)
        self.rules = [{'name':'Tarde', 'enabled':True, 'days':[0, 3], 'hours':[17], 'minutes':[0, 15], 'extra':'keep'},
                      {'name':'Noche', 'enabled':True, 'days':[2, 5], 'schedules':[[19, 0],[19, 15]]},
                      {'name':'Sin días', 'enabled':False, 'days':[], 'schedules':[[19, 0]]}]

    @staticmethod
    def button(dialog, text):
        return next(button for button in dialog.findChildren(QtWidgets.QPushButton) if button.text() == text)

    def edit(self, initial, plan, *, toks=False):
        original_exec = QtWidgets.QDialog.exec
        selected = 0
        statuses = iter(plan)

        def simulate(dialog):
            nonlocal selected
            title = dialog.windowTitle()
            if title.startswith('Exclusiones'):
                for selected, *_ in plan:
                    dialog.findChild(QtWidgets.QListWidget).setCurrentRow(selected)
                    self.button(dialog, 'Editar regla').click()
                return QtWidgets.QDialog.Accepted
            if title == 'Editar exclusión':
                checks = dialog.findChildren(QtWidgets.QCheckBox)
                self.assertEqual(len(checks), 1)
                _, _, accept_rule = next(statuses)
                self.button(dialog, 'Gestionar horarios').click()
                return QtWidgets.QDialog.Accepted if accept_rule else QtWidgets.QDialog.Rejected
            if title == 'Gestionar horarios de la regla':
                _, action, _ = next(it for it in plan if it[0] == selected)
                checks = dialog.findChildren(QtWidgets.QCheckBox)
                self.assertEqual([c.isChecked() for c in checks], [i in initial[selected]['days'] for i in range(7)])
                self.assertEqual(len(checks), 7)
                self.assertTrue(all(c.accessibleName() for c in checks))
                dialog.show()
                self.app.processEvents()
                all_days = self.button(dialog, 'Marcar todos los días de la semana')
                no_days = self.button(dialog, 'Desmarcar todos los días de la semana')
                all_days.setFocus()
                QtTest.QTest.keyClick(all_days, QtCore.Qt.Key_Tab)
                self.assertIs(dialog.focusWidget(), no_days)
                QtTest.QTest.keyClick(no_days, QtCore.Qt.Key_Tab)
                self.assertIs(dialog.focusWidget(), checks[0])
                if os.environ.get('SRB_HOURLY_WEEKDAYS_SCREENSHOT'):
                    dialog.grab().save(os.environ['SRB_HOURLY_WEEKDAYS_SCREENSHOT'])
                if action in ('apply', 'cancel'):
                    QtTest.QTest.keyClick(all_days, QtCore.Qt.Key_Space)
                    self.assertTrue(all(c.isChecked() for c in checks))
                    QtTest.QTest.keyClick(no_days, QtCore.Qt.Key_Space)
                    self.assertFalse(any(c.isChecked() for c in checks))
                    QtTest.QTest.keyClick(checks[4], QtCore.Qt.Key_Space)
                    self.assertEqual([i for i,c in enumerate(checks) if c.isChecked()], [4])
                return QtWidgets.QDialog.Rejected if action == 'cancel' else QtWidgets.QDialog.Accepted
            return original_exec(dialog)

        with patch.object(QtWidgets.QDialog, 'exec', simulate):
            self.dialog._manage_time_exclusions(initial, toks=toks)

    def test_move_is_lossless_for_multiple_rules(self):
        before = copy.deepcopy(self.rules)
        self.edit(self.rules, [(0, 'keep', True),(1, 'keep', True),(2, 'keep', True)])
        self.assertEqual(before, self.rules)
        for day in range(7):
            for hour in range(24):
                for minute in range(60):
                    self.assertEqual(rules_match(self.rules,hour,minute,day,range(60)),
                                     rules_match(before,hour,minute,day,range(60)))

    def test_new_days_only_after_both_ok_buttons(self):
        before = copy.deepcopy(self.rules)
        self.edit(self.rules, [(0, 'cancel', True),(1, 'apply', False),(2, 'apply', True)])
        self.assertEqual(self.rules[:2], before[:2])
        self.assertEqual(self.rules[2], {**before[2], 'days':[4]})
        self.assertFalse(rules_match(self.rules,19,0,4,range(60)), 'disabled rule never takes effect')

    def test_toks_days_are_in_manager_and_preserve_legacy_times_and_mode(self):
        rules = [{'name':'Tok', 'enabled':True, 'days':[0], 'hours':[17], 'mode':'Desactivar toks horarios', 'extra':'keep'}]
        before = copy.deepcopy(rules)
        self.edit(rules, [(0, 'cancel', True)], toks=True)
        self.assertEqual(rules, before)
        self.edit(rules, [(0, 'apply', False)], toks=True)
        self.assertEqual(rules, before)
        self.edit(rules, [(0, 'apply', True)], toks=True)
        self.assertEqual(rules, [{**before[0], 'days':[4]}])
        self.assertTrue(rules_match(rules,17,29,4,[29,59]))
        self.assertTrue(rules_match(rules,17,59,4,[29,59]))
        self.assertFalse(rules_match(rules,17,29,0,[29,59]))
