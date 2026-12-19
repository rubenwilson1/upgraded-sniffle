import datetime as dt
from unittest import TestCase

import informativo
import promos
import publicidad
from programme_exclusions import excluded, make_config, prevents_global_hours, weekly_slots


class ScopedExclusions(TestCase):
    def test_day_of_week_and_date_are_independent(self):
        cfg = make_config({}, [{'days':[4], 'hours':[10]}, {'dates':['2026-12-25'], 'hours':None}])
        self.assertTrue(excluded(dt.datetime(2026,12,18,10,59),cfg))
        self.assertFalse(excluded(dt.datetime(2026,12,18,11),cfg))
        self.assertFalse(excluded(dt.datetime(2026,12,19,10),cfg))
        self.assertTrue(excluded(dt.datetime(2026,12,25,23,59),cfg))
        self.assertFalse(excluded(dt.datetime(2026,12,26,10),cfg))

    def test_rollback_conservatively_excludes_whole_days_only_for_scoped_rules(self):
        cfg = make_config({'hours':[0]}, [{'days':[4],'hours':[10]}, {'dates':['2026-12-24'],'hours':[19]}])
        for when in (dt.datetime(2026,12,18,10), dt.datetime(2026,12,18,11), dt.datetime(2026,12,24,19),
                     dt.datetime(2026,12,24,20), dt.datetime(2026,12,26,10)):
            old_would_exclude = when.weekday() in cfg['days'] or when.date().isoformat() in cfg['dates'] or when.hour in cfg['hours']
            if excluded(when,cfg):
                self.assertTrue(old_would_exclude)
        friday = dt.datetime(2026,12,18,11)
        self.assertIn(friday.weekday(),cfg['days'])
        self.assertFalse(excluded(friday,cfg))
        self.assertTrue(excluded(dt.datetime(2026,12,20,0),cfg))
        self.assertFalse(excluded(dt.datetime(2026,12,20,10),cfg))

    def test_not_possible_to_combine_new_rules_into_global_hour(self):
        rules = [{'days':[0,1,2,3,4], 'hours':[10]}, {'days':[5,6], 'hours':[10]}]
        self.assertFalse(prevents_global_hours(rules))
        self.assertFalse(prevents_global_hours([{'days':list(range(7)), 'hours':[10]}]))
        self.assertTrue(prevents_global_hours([rules[0], {'dates':['2026-12-26'], 'hours':None}]))
        self.assertEqual(weekly_slots([{'days':'1,5','time':'10:00:00'}, {'days':[3],'time':'12:00'}]),
                         {(0,10),(4,10),(3,12)})

    def test_the_three_managers_use_scoped_time(self):
        cfg = make_config({}, [{'days':[4], 'hours':[10]}])
        stop, allow = dt.datetime(2026,12,18,10), dt.datetime(2026,12,18,11)
        current = {'_publicidad': True, '_queued_at': 1}
        self.assertIsNone(publicidad.first_pending_publicidad([current],now=stop,exclusions=cfg,expired=lambda _:False))
        self.assertIs(publicidad.first_pending_publicidad([current],now=allow,exclusions=cfg,expired=lambda _:False), current)
        schedule = [dict(name='Promo',days='5',time=when.time().isoformat(),quantity=1) for when in (stop,allow)]
        config = promos.config_from({'enabled':True,'schedules':schedule,'exclusions':cfg})
        self.assertFalse(promos.offers(config,stop,set()))
        self.assertEqual(len(promos.offers(config,allow,set())),1)
        event = dict(name='Informativo',param='voz.wav',action='Reproducir Archivo de Audio...',
                     schedules=[dict(time=when.time().isoformat(),days=[4]) for when in (stop,allow)])
        self.assertFalse(informativo.eligible_at([event],stop,[stop],cfg))
        self.assertEqual(informativo.eligible_at([event],allow,[allow],cfg),[event])

    def test_annual_exclusion_repeats_without_rewrite_and_fixed_date_does_not(self):
        cfg = make_config({}, [{'dates':['2026-12-24'],'hours':None},
                               {'annual_dates':['12-25'],'hours':[10]},
                               {'annual_dates':['02-29'],'hours':None}],today=dt.date(2026,12,18))
        for year in (2026,2027,2028,2031,2099,2100,2400):
            self.assertTrue(excluded(dt.datetime(year,12,25,10,59),cfg))
            self.assertFalse(excluded(dt.datetime(year,12,25,11),cfg))
            self.assertEqual(excluded(dt.datetime(year,12,24,11),cfg),year==2026)
        self.assertTrue(excluded(dt.datetime(2028,2,29),cfg))
        self.assertFalse(excluded(dt.datetime(2027,2,28),cfg))
        self.assertFalse(excluded(dt.datetime(2027,3,1),cfg))
        rollback = {k:v for k,v in cfg.items() if k!='scoped_v2'}
        self.assertTrue(excluded(dt.datetime(2028,12,25,11),rollback))
        self.assertFalse(excluded(dt.datetime(2029,12,25,11),rollback))

    def test_tocks_and_hourly_use_the_actual_occurrence_date(self):
        import native_scheduler
        yearly = {'annual_dates':['12-25'], 'days':[], 'schedules':[], 'enabled':True}
        fixed = {'dates':['2026-12-25'], 'days':[], 'schedules':[[10,29]], 'enabled':True,
                 'mode':'Reproducir en superposición'}
        sunday = {'days':[6], 'schedules':[[10,59]], 'enabled':True}
        self.assertEqual(native_scheduler.rules_match_at([yearly,fixed,sunday],dt.datetime(2026,12,25,10,29)),[yearly,fixed])
        self.assertEqual(native_scheduler.rules_match_at([yearly,fixed,sunday],dt.datetime(2027,12,25,10,29)),[yearly])
        self.assertEqual(native_scheduler.rules_match_at([yearly,fixed,sunday],dt.datetime(2028,12,24,10,59)),[sunday])
        self.assertEqual(native_scheduler.rules_match_at([yearly,fixed,sunday],dt.datetime(2028,12,24,10,29)),[])
        self.assertEqual(native_scheduler.rules_match_at([dict(yearly,enabled=False)],dt.datetime(2028,12,25,10,29)),[])
