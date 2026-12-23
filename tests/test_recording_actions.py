import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import unittest
from PySide6.QtWidgets import QApplication
from recording_actions import action_groups, action_rows, as_grid, clock_grid, flatten_groups, parse_times, validated_action
from recording_schedule_ui import RecordingSchedulePanel, RecordingWindowEditor


class RecordingActionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_strict_24_hour_list_ignores_spaces_and_duplicates(self):
        self.assertEqual(parse_times(' 12:00, 11:00 , 12:00, 00:00 '), ['00:00','11:00','12:00'])
        for raw in ('', '09:00,', '09:00,,10:00', '9:00', '24:00', '01:60', '09:00;10:00'):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                parse_times(raw)

    def test_minutes_and_hours_grid_validation_and_distinct_legacy_pairs(self):
        self.assertEqual(clock_grid('12, 1, 12', '25, 55'), ['01:25', '01:55', '12:25', '12:55'])
        self.assertEqual(as_grid(['01:25', '01:55', '12:25', '12:55']), ('1, 12', '25, 55'))
        self.assertIsNone(as_grid(['01:25', '12:55']))
        for hours, minutes in (('', '0'), ('1,,2', '0'), ('24', '0'), ('7', '60'), ('7', '0,'), ('-1', '5')):
            with self.subTest(hours=hours, minutes=minutes), self.assertRaises(ValueError):
                clock_grid(hours, minutes)

    def test_rule_group_keeps_slots_and_disable_does_not_delete_old_rule(self):
        legacy = dict(name='Igual', action='start', times=['05:00', '09:15'], days=[0])
        grouped = [dict(name='Igual', group_id='test-01', action=action,
                        times=times, days=days, dates=dates)
                   for action, times, days, dates in (
                       ('start', ['01:00', '12:00'], [0], []),
                       ('stop', ['01:25', '12:25'], [], ['2026-12-24']))]
        old, new = action_groups([legacy, *grouped])
        self.assertEqual(len(old['slots']), 1)
        self.assertEqual(len(new['slots']), 2)
        new['active'] = False
        self.assertEqual(flatten_groups([old, new]), action_rows([legacy, *[dict(row, active=False) for row in grouped]]))

    def test_keeps_both_actions_and_weekdays_or_dates_without_inventing_any(self):
        row = dict(name='Prueba temporal', action='stop', times='11:25, 12:25', days=[2, 0, 2], dates=['2026-12-23'])
        self.assertEqual(validated_action(row), dict(row, times=['11:25', '12:25'], days=[0,2], active=True))
        self.assertEqual(action_rows([dict(row, action='unknown'), dict(row, days=[], dates=[])]), [])
        self.assertFalse(action_rows([dict(row, action='start', active=False)])[0]['active'])

    def test_accessible_editor_and_list_toggle_preserve_legacy_and_rule_values(self):
        old = dict(enabled=True, windows=[dict(name='Franja antigua', start='23:30', end='00:15', days=[0], dates=['2026-12-23'], active=True),
            dict(name='Continua antigua', start='12:00', end='06:00', start_date='2026-12-24', end_date='2026-12-26')])
        new = [dict(name='Regla de prueba', action='start', times=['11:00','12:00'], days=[0])]
        panel = RecordingSchedulePanel(None, old, new)
        editor = RecordingWindowEditor(panel, None, is_action=True)
        editor.show(); self.app.processEvents()
        self.assertFalse(editor.start.isVisible())
        self.assertFalse(editor.range_start.isVisible())
        self.assertTrue(editor.action.isVisible())
        self.assertEqual(editor.action.accessibleName(), 'Acción')
        editor.name.setText('Detención de prueba')
        editor.action.setCurrentIndex(editor.action.findData('stop'))
        editor.times.setText('11:25, 12:25')
        editor.days[0].setChecked(True)
        editor._save()
        self.assertEqual(editor.result_row['action'], 'stop')
        self.assertEqual(editor.result_row['times'], ['11:25','12:25'])
        panel.listing.setCurrentRow(2)
        self.assertIn('Iniciar grabación', panel.listing.currentItem().text())
        original = panel.value()
        self.assertEqual(panel.toggle.text(), 'Desactivar')
        panel.toggle.click()
        self.assertEqual(panel.toggle.text(), 'Activar')
        self.assertEqual(panel.action_value()[0], validated_action(dict(new[0], active=False)))
        self.assertEqual(panel.value(), original)
        panel.toggle.click()
        self.assertEqual(panel.action_value()[0], validated_action(new[0]))


class RecordingActionRuntimeTests(unittest.TestCase):
    def setUp(self):
        from recording_schedule import RecordingSchedule
        from types import SimpleNamespace
        self.runtime = RecordingSchedule()
        self.recorder = SimpleNamespace(is_recording=False)
        self.effects = []
        self.windows = dict(enabled=True, windows=[])
        self.rules = []

    def rule(self, action, times, days=(0,), active=True, dates=()):
        return dict(name=action, action=action, times=times, days=list(days), dates=list(dates), active=active)

    def tick(self, at):
        from datetime import datetime
        def start():
            self.effects.append('start')
            self.recorder.is_recording = True
            return True
        def stop():
            self.effects.append('stop')
            self.recorder.is_recording = False
        self.runtime.tick(datetime.fromisoformat(at), self.windows, self.recorder, start, stop, action_data=self.rules)

    def test_multiple_starts_and_stops_with_duplicates_and_date_union(self):
        self.rules = [self.rule('start', '10:00, 10:00, 10:30', dates=('2026-12-21',)), self.rule('stop', '10:25, 10:55')]
        for time in ('09:59', '10:00:00', '10:00:01', '10:24', '10:25', '10:26', '10:30', '10:55'):
            self.tick('2026-12-21T'+time)
        self.assertEqual(self.effects, ['start', 'stop', 'start', 'stop'])

    def test_stop_does_nothing_to_manual_recording_or_when_idle(self):
        self.rules = [self.rule('stop', '10:25, 10:55')]
        self.tick('2026-12-21T10:25')
        self.recorder.is_recording = True
        self.tick('2026-12-21T10:55')
        self.assertEqual(self.effects, [])
        self.assertTrue(self.recorder.is_recording)

    def test_disabling_rules_does_not_close_active_take(self):
        self.rules = [self.rule('start', '10:00, 11:00'), self.rule('stop', '10:25, 10:55')]
        self.tick('2026-12-21T10:00')
        self.rules = [dict(row, active=False) for row in self.rules]
        self.tick('2026-12-21T10:25')
        self.assertTrue(self.recorder.is_recording)
        self.rules = [self.rules[0], dict(self.rules[1], active=True)]
        self.tick('2026-12-21T10:26')
        self.tick('2026-12-21T10:55')
        self.tick('2026-12-21T11:00')
        self.assertEqual(self.effects, ['start','stop'])

    def test_collision_prefers_stop_and_a_clock_rewind_does_not_restart(self):
        self.rules = [self.rule('start', '10:00, 10:10'), self.rule('stop', '10:10')]
        for time in ('10:00', '10:10', '10:10:50', '10:00:10', '10:10:20'):
            self.tick('2026-12-21T'+time)
        self.assertEqual(self.effects, ['start','stop'])

    def test_group_crosses_midnight_only_at_explicit_action_and_right_date(self):
        self.rules = [dict(self.rule('start', '23:55', days=(), dates=('2026-12-21',)), group_id='late'),
                      dict(self.rule('stop', '00:25', days=(), dates=('2026-12-22',)), group_id='late')]
        for time in ('2026-12-21T23:55', '2026-12-22T00:00', '2026-12-22T00:24'):
            self.tick(time)
            self.assertTrue(self.recorder.is_recording, time)
        self.tick('2026-12-22T00:25')
        self.tick('2026-12-22T23:55')
        self.assertEqual(self.effects, ['start', 'stop'])

    def test_overlapping_groups_do_not_restart_and_explicit_stop_wins(self):
        self.rules = [dict(self.rule('start', '09:00, 09:25, 09:30'), group_id='a'),
                      dict(self.rule('start', '09:10, 09:25'), group_id='b'),
                      dict(self.rule('stop', '09:25, 09:55'), group_id='b')]
        for at in ('09:00', '09:10', '09:25', '09:25:30', '09:30', '09:55'):
            self.tick('2026-12-21T' + at)
        self.assertEqual(self.effects, ['start', 'stop', 'start', 'stop'])
        self.assertFalse(self.recorder.is_recording)

    def test_edit_does_not_add_a_start_in_a_minute_already_seen(self):
        self.tick('2026-12-21T10:00')
        self.rules = [self.rule('start', '10:00, 10:30')]
        self.tick('2026-12-21T10:00:35')
        self.tick('2026-12-21T10:15')
        self.assertEqual(self.effects, [])
        self.tick('2026-12-21T10:30')
        self.assertEqual(self.effects, ['start'])

    def test_explicit_stop_of_legacy_auto_capture_does_not_restart_same_interval(self):
        self.windows['windows'] = [dict(name='Franja', start='23:30', end='00:45', days=[0])]
        self.rules = [self.rule('stop', '00:15', days=(), dates=('2026-12-22',))]
        for time in ('2026-12-21T23:30', '2026-12-22T00:14', '2026-12-22T00:15', '2026-12-22T00:16', '2026-12-22T00:45'):
            self.tick(time)
        self.assertEqual(self.effects, ['start','stop'])

    def test_manual_stop_then_manual_start_keeps_new_session_safe(self):
        self.rules = [self.rule('start', '10:00'), self.rule('stop','10:55')]
        self.tick('2026-12-21T10:00')
        self.runtime.manual_stop()
        self.recorder.is_recording = False
        self.tick('2026-12-21T10:00:15')
        self.assertFalse(self.recorder.is_recording)
        self.recorder.is_recording = True
        self.tick('2026-12-21T10:55')
        self.assertEqual(self.effects, ['start'])
        self.assertTrue(self.recorder.is_recording)
