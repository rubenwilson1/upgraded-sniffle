import datetime as dt
from types import SimpleNamespace
import unittest

from recording_schedule import RecordingSchedule, occurrences, settings, validated_row


class RecordingScheduleTests(unittest.TestCase):
    def setUp(self):
        self.schedule = RecordingSchedule()
        self.recorder = SimpleNamespace(is_recording=False)
        self.effects = []

    def tick(self, when, data):
        def start():
            self.effects.append('start')
            self.recorder.is_recording = True
            return True
        def stop():
            self.effects.append('stop')
            self.recorder.is_recording = False
        self.schedule.tick(dt.datetime.fromisoformat(when), data, self.recorder, start, stop)

    def test_union_of_weekdays_and_specific_dates_crosses_midnight(self):
        row = validated_row(dict(name='Noche', start='23:30', end='00:15', days=[0], dates=['2026-12-19']))
        for when in ('2026-12-19T23:40', '2026-12-20T00:00', '2026-12-21T23:30', '2026-12-22T00:14'):
            self.assertTrue(occurrences(dt.datetime.fromisoformat(when), [row]), when)
        for when in ('2026-12-19T23:29', '2026-12-20T00:15', '2026-12-20T23:40', '2026-12-26T23:40'):
            self.assertFalse(occurrences(dt.datetime.fromisoformat(when), [row]), when)
        self.assertFalse(occurrences(dt.datetime.fromisoformat('2026-12-19T23:40'), [dict(row, active=False)]))

    def test_adjacent_and_overlapping_windows_use_one_owned_recording(self):
        def row(start,end):
            return dict(name='A', start=start, end=end, days=[5])
        data = dict(enabled=True, windows=[row('10:00','10:20'), row('10:10','10:30'), row('10:30','10:50')])
        for when in ('09:59','10:07','10:11','10:29','10:30','10:45','10:50','10:55'):
            self.tick('2026-12-19T'+when,data)
        self.assertEqual(self.effects, ['start','stop'])

    def test_manual_recording_is_not_closed_at_the_end_of_a_window(self):
        data = dict(enabled=True, windows=[dict(name='A', start='10:00', end='10:10', days=[5])])
        self.recorder.is_recording = True
        for hour in ('09:50','10:00','10:10'):
            self.tick('2026-12-19T'+hour,data)
        self.assertEqual(self.effects, [])
        self.assertTrue(self.recorder.is_recording)

    def test_manual_stop_stays_stopped_until_a_distinct_window(self):
        def row(start,end):
            return dict(name='A', start=start, end=end, days=[5])
        data = dict(enabled=True, windows=[row('10:00','10:10'),row('10:20','10:40')])
        self.tick('2026-12-19T10:02',data)
        self.schedule.manual_stop()
        self.recorder.is_recording = False
        self.tick('2026-12-19T10:04',data)
        self.tick('2026-12-19T10:20',data)
        self.tick('2026-12-19T10:21',dict(data,enabled=False))
        self.assertEqual(self.effects, ['start','start','stop'])

    def test_invalid_date_or_missing_schedule_cannot_start_accidental_recording(self):
        self.assertEqual(settings({'enabled':True, 'windows':[
            dict(name='Fecha imposible', start='10:00', end='10:01', dates=['2026-02-29']),
            dict(name='Sin fin', start='10:00', end='10:00', days=[0]),
            dict(name='Sin días sin fechas', start='10:00', end='10:01'),
            dict(name='Sin nombre', start='10:00', end='10:01', days=[7]),
        ]}), dict(enabled=True,windows=[]))
        self.assertEqual(settings(None),dict(enabled=False,windows=[]))
