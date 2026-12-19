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

    def test_folder_supplies_multiple_random_candidates_but_never_repeats(self):
        with TemporaryDirectory() as root:
            folder = Path(root) / 'promos'
            folder.mkdir()
            a, b, c = [str(folder / name) for name in ('a.wav', 'b.mp3', 'c.wav')]
            rotation = str(folder / 'archivo.rot')
            for path in (a, b, c, rotation):
                Path(path).touch()
            disabled = str(Path(root) / 'no-emitir')
            items = [dict(path=str(folder), kind=promos.FOLDER), dict(path=a),
                     dict(path=disabled, kind=promos.FOLDER, enabled=False)]
            scanned = []
            def list_folder(path):
                scanned.append(path)
                return [a, b, a, c, rotation]
            selected, cursor = promos.select_tanda(items, 6, folder_files=list_folder, randomize=list.reverse)
            self.assertEqual(selected, (c, a, b))
            self.assertEqual(cursor, str(folder))
            self.assertEqual(scanned, [str(folder)])
            self.assertEqual(promos.select_tanda(items,1,cursor,folder_files=list_folder,randomize=list.reverse)[0], (a,))
            self.assertEqual(set(promos.select_tanda(items[:1],3)[0]), {a,b,c})
            self.assertEqual(promos.select_tanda(items[:1],1,folder_files=lambda _: [rotation]), ((), None))

    def test_rotation_only_advances_when_source_is_selected(self):
        with TemporaryDirectory() as root:
            a, b, c, rotation = [str(Path(root)/f) for f in ('a.wav','b.wav','c.wav','r.rot')]
            for path in (a,b,c,rotation):
                Path(path).touch()
            items = [{'path':a},{'path':rotation,'kind':promos.ROT}]
            results = iter([b,c]); used = []
            def choose(path):
                used.append(path)
                return next(results)
            selected,cursor = promos.select_tanda(items,1,rotation_next=choose)
            self.assertEqual(selected,(a,))
            self.assertEqual(used,[])
            selected,cursor = promos.select_tanda(items,1,cursor,rotation_next=choose)
            self.assertEqual(selected,(b,))
            self.assertEqual(cursor,rotation)
            selected,cursor = promos.select_tanda(items,2,cursor,rotation_next=choose)
            self.assertEqual(selected,(a,c))
            self.assertEqual(used,[rotation,rotation])


class PromoValidity(unittest.TestCase):
    def test_dates_are_inclusive_and_applied_at_the_actual_play_time(self):
        import datetime as dt
        item = dict(enabled=True,starts='2026-12-24',expires='2026-12-25')
        self.assertFalse(promos.item_eligible(item,dt.datetime(2026,12,23,23,59)))
        self.assertTrue(promos.item_eligible(item,dt.datetime(2026,12,24)))
        self.assertTrue(promos.item_eligible(item,dt.datetime(2026,12,25,23,59)))
        self.assertFalse(promos.item_eligible(item,dt.datetime(2026,12,26)))
        self.assertFalse(promos.item_eligible(dict(item,expires='02-30'),dt.datetime(2026,12,25)))
        self.assertTrue(promos.item_eligible({},dt.datetime(2026,12,26)))

    def test_annual_dates_repeat_and_wrap_across_new_year(self):
        import datetime as dt
        annual=dict(starts='12-24',expires='01-06')
        for year in (2026,2027,2028,2030):
            for month,day in ((1,1),(1,6),(12,24),(12,31)):
                self.assertTrue(promos.item_eligible(annual,dt.datetime(year,month,day)),(year,month,day))
            for month,day in ((1,7),(6,10),(12,23)):
                self.assertFalse(promos.item_eligible(annual,dt.datetime(year,month,day)),(year,month,day))
        christmas=dict(starts='12-25',expires='12-25')
        self.assertTrue(promos.item_eligible(christmas,dt.datetime(2028,12,25)))
        self.assertFalse(promos.item_eligible(christmas,dt.datetime(2028,12,26)))

    def test_annual_single_bounds_and_fixed_bound_still_apply_independently(self):
        import datetime as dt
        self.assertFalse(promos.item_eligible(dict(starts='12-24'),dt.datetime(2027,12,23)))
        self.assertTrue(promos.item_eligible(dict(starts='12-24'),dt.datetime(2027,12,24)))
        self.assertTrue(promos.item_eligible(dict(expires='01-06'),dt.datetime(2027,1,6)))
        self.assertFalse(promos.item_eligible(dict(expires='01-06'),dt.datetime(2027,1,7)))
        both=dict(starts='2027-12-24',expires='12-31')
        self.assertFalse(promos.item_eligible(both,dt.datetime(2026,12,25)))
        self.assertTrue(promos.item_eligible(both,dt.datetime(2027,12,25)))
        leap=dict(starts='02-29',expires='02-29')
        self.assertTrue(promos.item_eligible(leap,dt.datetime(2028,2,29)))
        for month,day in ((2,28),(3,1)):
            self.assertFalse(promos.item_eligible(leap,dt.datetime(2027,month,day)))

    def test_expired_folder_and_future_rotation_do_not_get_selected(self):
        import datetime as dt
        from pathlib import Path
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as root:
            base = Path(root)
            live,future,expired = map(str,(base/'live.wav',base/'future.rot',base/'expired'))
            items = [dict(path=expired,kind=promos.FOLDER,expires='2026-12-25'),
                     dict(path=future,kind=promos.ROT,starts='2026-12-27'),dict(path=live)]
            sources={}
            result,_ = promos.select_tanda(items,5,now=dt.datetime(2026,12,26),isfile=lambda _:True,
                       folder_files=lambda _:self.fail('expired folder opened'),
                       rotation_next=lambda _:self.fail('future rotation opened'),selected_sources=sources)
            self.assertEqual(result,(live,))
            self.assertEqual(sources,{live:live})
