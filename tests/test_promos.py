from datetime import datetime as dt
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import promos


class Promos(unittest.TestCase):
    def setUp(self):
        self.stamp = dt(2026,12,14,14,0,0)
        self.config = promos.config_from(dict(enabled=True, schedules=[
            dict(name='Tarde', time='14:00:00', days='1,2', quantity=2, wait_seconds=15)]))

    def test_queued_once_and_mode_matches_advertising(self):
        seen = set()
        items = promos.offers(self.config, self.stamp, seen)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]['_promo_quantity'], 2)
        self.assertEqual(items[0]['wait_seconds'],15)
        self.assertFalse(items[0]['immediate'])
        self.assertFalse(items[0].get('_publicidad'))
        self.assertEqual(promos.offers(self.config, self.stamp.replace(second=18), seen), [])
        self.config['schedules'][0]['immediate'] = True
        other = promos.offers(self.config,self.stamp,set())[0]
        self.assertTrue(other['immediate'])
        self.assertEqual(other['wait_seconds'],0)

    def test_disabled_excluded_outside_window_do_not_enqueue(self):
        self.assertEqual(promos.offers(self.config, self.stamp.replace(minute=1),set()),[])
        self.assertEqual(promos.offers(self.config, self.stamp.replace(day=16),set()),[])
        event = promos.offers(self.config,self.stamp,set())[0]
        for rule in ({'hours':[14]}, {'days':[0]}, {'dates':['2026-12-14']}):
            self.config['exclusions']=rule
            self.assertEqual(promos.offers(self.config,self.stamp,set()),[])
            self.assertFalse(promos.eligible_event(self.config,event,self.stamp))
        self.config['exclusions'] = {}
        self.config['enabled'] = False
        self.assertEqual(promos.offers(self.config,self.stamp,set()),[])

    def test_quantity_rotates_without_repeating_or_using_non_promo_files(self):
        with TemporaryDirectory() as root:
            a,b,c,d,e = [str(Path(root)/name) for name in ('a.wav','b.mp3','c.wav','disabled.wav','hidden.m3u')]
            for path in (a,b,c,d,e):
                Path(path).touch()
            items = [{'path':a},{'path':b},{'path':c},{'path':a},{'path':d, 'enabled':False},
                     {'path':e},{'path':str(Path(root)/'missing.wav')}]
            chosen,cursor = promos.select_tanda(items,2)
            self.assertEqual(chosen,(a,b))
            rotated,_ = promos.select_tanda(items,2,cursor)
            self.assertEqual(rotated,(c,a))
            no_repeat,_ = promos.select_tanda(items,5)
            self.assertEqual(no_repeat,(a,b,c))
