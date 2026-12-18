import copy
import datetime as dt
import unittest
from types import SimpleNamespace

import informativo
import native_scheduler


class NewsTransfer(unittest.TestCase):
    def setUp(self):
        self.news = dict(name='Un evento cualquiera', action='Reproducir Archivo de Audio...',
                         param='C:/radio/audio.mp3', schedules=[dict(time='11:00',days=[0,1]),
                         dict(time='19:20:03',days=[0])], priority='Alta')

    def test_all_passes_moved_once(self):
        original = copy.deepcopy(self.news)
        old, new = informativo.staged_transfer([self.news], [], 0, original)
        self.assertEqual(self.news, original)
        for stamp in (dt.datetime(2026,12,14,11), dt.datetime(2026,12,15,11), dt.datetime(2026,12,14,19,20,3)):
            self.assertEqual(len(native_scheduler.due_events(old+new,stamp)),1)
        self.assertIn('19:20:03: Lunes', informativo.describe(original))
        self.assertIn('11:00: Lunes, Martes', informativo.describe(original))
        self.assertEqual(new[0]['priority'], original['priority'])

    def test_stale_failed_and_unsupported_are_unchanged(self):
        original = copy.deepcopy(self.news)
        with self.assertRaises(ValueError):
            informativo.staged_transfer([self.news], [], 1, original)
        with self.assertRaises(ValueError):
            informativo.staged_transfer([self.news], [], 0, dict(original,param='changed'))
        other = dict(original, action='Iniciar retransmisión')
        with self.assertRaises(ValueError):
            informativo.staged_transfer([other], [], 0, other)
        self.assertEqual(self.news, original)
        self.assertNotIn('disabled', other)

    def test_dates_and_rss_are_preserved_and_url_is_redacted_in_preview(self):
        news = dict(self.news, action='Reproducir podcast (RSS)',param='https://name:private@example.invalid/rss?token=hidden',
                    emission_dates=['2026-12-17'],podcast_download=True)
        old, new = informativo.staged_transfer([news],[],0,news)
        self.assertEqual(new[0]['emission_dates'],news['emission_dates'])
        self.assertTrue(new[0]['podcast_download'])
        self.assertNotIn('private',informativo.describe(news))
        self.assertNotIn('hidden',informativo.describe(news))
        self.assertEqual(len(native_scheduler.due_events(old+new,dt.datetime(2026,12,17,11))),1)
        with self.assertRaises(ValueError):
            informativo.staged_transfer([news],new,0,news)

    def test_excluded_pass_never_enters_queue_on_clock_catch_up(self):
        t1=dt.datetime(2026,12,14,13,59,59)
        t2=dt.datetime(2026,12,14,14,0)
        ev=dict(self.news, immediate=True, schedules=[dict(time='13:59:59',days=[0])])
        matches=lambda cfg:informativo.eligible_at([ev],t2,[t1,t2],cfg)
        self.assertEqual(matches({'hours':[13]}),[])
        self.assertEqual(matches({'dates':['2026-12-14']}),[])
        self.assertEqual(matches({'days':[0]}),[])
        self.assertEqual(matches({}),[ev])
        later=dict(ev,schedules=[dict(time='14:00',days=[0])])
        self.assertEqual(informativo.eligible_at([ev,later],t2,[t1,t2],{'hours':[13]}),[later])

    def test_transfer_removes_planner_positions_and_can_restore_them(self):
        self.news['schedules'][0]['planner_position'] = 3
        events, bulletins = informativo.staged_transfer([self.news], [], 0, self.news)
        self.assertNotIn('planner_position', bulletins[0]['schedules'][0])
        self.assertEqual(events[0]['schedules'][0]['planner_position'], 3)
        restored = informativo.restore_original(events, bulletins[0]['_informativo_transfer'])
        self.assertFalse(restored[0]['disabled'])
        self.assertEqual(restored[0]['schedules'], self.news['schedules'])
        self.assertTrue(events[0]['disabled'])

    def test_upcoming_filters_exclusions_and_ignores_non_news_actions(self):
        now = dt.datetime(2026, 12, 14, 10, 59, 57)
        end = dt.datetime(2026, 12, 14, 11, 0, 3)
        other = dict(self.news, action='Iniciar retransmisión')
        engine = SimpleNamespace(informativo_events=[self.news, other], informativo_exclusions={})
        self.assertEqual(informativo.upcoming(engine, now, end), [self.news])
        engine.informativo_exclusions = {'hours': [11]}
        self.assertEqual(informativo.upcoming(engine, now, end), [])
