import unittest

from enlatados import apply_live_order, inventory, live_inventory, make_times


class ProgramasEnlatados(unittest.TestCase):
    def test_programme_date_exclusion_neither_moves_weekly_order_nor_stops_another_show(self):
        from datetime import datetime
        from enlatados import due, elapsed_passes, positions, settings
        monday = datetime(2026,12,14,12)
        next_monday = monday.replace(day=21)
        show = dict(id='one',name='Uno',files=['one.wav'],excluded_dates=['12-14'],
                    schedule_groups=[dict(weekdays=[1],hours='12,13',minutes='0',seconds='0')],
                    dated_schedule_groups=[dict(date='2026-12-14',hours='12',minutes='0',seconds='0')])
        second = dict(show,id='two', name='Dos', excluded_dates=[])
        saved = settings(dict(programmes=[show,second]))
        self.assertEqual([row[1]['id'] for row in due(saved,[monday],monday)],['two'])
        self.assertEqual([(row[1]['id'],row[2]) for row in due(saved,[next_monday],next_monday)], [('one',0),('two',0)])
        self.assertEqual(positions(show),positions(second))
        self.assertEqual(elapsed_passes(saved,show,next_monday),[])
        self.assertEqual([at for at,_ in elapsed_passes(saved,second,next_monday)],[monday])

    def test_hand_ordered_h_show_keeps_thursday_after_wednesday(self):
        names = [f'{day} {number}.mp3' for day in ('lunes','martes','miércoles','jueves','viernes') for number in (1,2)]
        current = sorted(names)
        self.assertEqual(current[0], 'jueves 1.mp3')
        self.assertEqual(inventory(names, current), [(name,'ordered') for name in names])
        edited = [name for name in current if name != 'martes 2.mp3'] + ['extra.mp3','../fuera.mp3']
        self.assertEqual(inventory(names, edited)[3], ('martes 2.mp3','missing'))
        self.assertEqual(inventory(names, edited)[-1], ('extra.mp3','new'))
        self.assertEqual(inventory(names, current), [(name,'ordered') for name in names])

    def test_live_list_removes_deleted_files_without_rewriting_the_calendar(self):
        saved = ['lunes 1.mp3','lunes 2.mp3','martes 1.mp3']
        current = ['lunes 1.mp3','martes 1.mp3','reemplazo.mp3']
        visible = live_inventory(saved,current)
        self.assertEqual([name for name,_ in visible],current)
        self.assertEqual(apply_live_order(saved,current),[*saved,'reemplazo.mp3'])
        self.assertEqual(live_inventory(saved,[]),[])
        self.assertEqual(apply_live_order(saved,[]),saved)
        self.assertEqual(apply_live_order(saved,[current[1],current[0],current[2]]),
                         [current[1],saved[1],current[0],current[2]])

    def test_each_hour_minute_and_second_combination_is_a_separate_pass(self):
        times = make_times([0,4], '14, 12', '25, 55', '1, 0')
        self.assertEqual(len(times), 8)
        self.assertEqual(times[0], {'days':[0,4], 'time':'12:25:00'})
        self.assertEqual(times[-1]['time'], '14:55:01')
        for args in (([], '12','5','0'), ([0],'24','5','0'), ([0],'12','5','60')):
            with self.assertRaises(ValueError):
                make_times(*args)

    def test_two_monday_passes_send_one_file_each_and_missing_does_not_shift(self):
        from datetime import datetime
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from enlatados import due, media, settings
        with TemporaryDirectory() as d:
            names=['lunes 1.mp3','lunes 2.mp3','martes 1.mp3','martes 2.mp3']
            for name in names:
                (Path(d)/name).touch()
            show=dict(id='h',name='H Show',folder=d,folder_mode='ordered',folder_order=names,
                      schedule_groups=[dict(weekdays=[1,2],hours='12',minutes='00,30',seconds='0')])
            spans=[datetime(2026,12,14,12,0), datetime(2026,12,14,12,30), datetime(2026,12,15,12,0)]
            config=settings(dict(programmes=[show]))
            offers=due(config,spans,spans[-1]);self.assertEqual(len(offers),3)
            self.assertEqual([Path(media(row,pos)[0][1]).name for _,row,pos in offers],names[:3])
            (Path(d)/names[1]).unlink()
            self.assertIsNone(media(show,1)[0])
            self.assertEqual(Path(media(show,2)[0][1]).name,names[2])
            config['exclusions']={'days':[0]}
            self.assertEqual([(at,pos) for at,_,pos in due(config,spans,spans[-1])],[(spans[-1],2)])

    def test_ambiguous_source_is_not_played_or_inferred(self):
        from enlatados import programme_source
        show=dict(files=['anything.wav'],folder='some folder')
        self.assertIsNone(programme_source(show))
        show['source']='folder'
        self.assertEqual(programme_source(show),'folder')

    def test_single_file_rss_and_random_each_produce_only_one_descriptor(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from enlatados import AUDIO, RSS, media
        with TemporaryDirectory() as d:
            files=[Path(d)/name for name in ('a.wav','b.wav')]
            for path in files:
                path.touch()
            self.assertEqual(media({'files':[str(files[0])]},7),((AUDIO,str(files[0])),None))
            self.assertEqual(media({'folder':d,'folder_mode':'random'},1,choose=lambda a:a[-1]),
                             ((AUDIO,str(files[1])),None))
        self.assertEqual(media({'podcast':'https://example.test/show.rss'},7),
                         ((RSS,'https://example.test/show.rss'),None))
        self.assertIsNone(media({'podcast':'file:///feed.rss'},7)[0])

    def test_only_upcoming_opted_in_active_rss_is_prefetched(self):
        from datetime import datetime
        from enlatados import settings, upcoming_downloads
        first = dict(id='r',name='RSS',podcast='https://example.test/show.rss',podcast_download=True,
                     schedule_groups=[dict(weekdays=[2],hours='0',minutes='02',seconds='0')])
        no_flag = dict(first,id='stream',podcast='https://example.test/stream.rss',podcast_download=False)
        inactive = dict(first,id='file',podcast='https://example.test/not-active.rss',files=['x.wav'],source='files')
        duplicate = dict(first,id='duplicate')
        start,end = datetime(2026,12,14,23,55),datetime(2026,12,15,0,5)
        cfg = settings(dict(programmes=[first,no_flag,inactive,duplicate]))
        self.assertEqual([row['param'] for row in upcoming_downloads(cfg,start,end)], [first['podcast']])
        cfg['exclusions'] = {'days':[1]}
        self.assertEqual(list(upcoming_downloads(cfg,start,end)),[])

    def test_random_folder_includes_nested_audio_without_changing_ordered_mode(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from enlatados import AUDIO, folder_files, media, random_folder_files
        with TemporaryDirectory() as d:
            root=Path(d)
            expected={Path('corte.wav'),Path('uno/corte.wav'),Path('uno/dos/corte.wav')}
            for path in expected | {Path('uno/dos/texto.txt'),Path('uno/.hidden.mp3')}:
                target=root/path
                target.parent.mkdir(parents=True,exist_ok=True)
                target.touch()
            try:
                (root/'uno/dos/volver').symlink_to(root,target_is_directory=True)
            except OSError:
                pass  # Windows runners may disallow creation of symbolic links
            self.assertEqual({Path(x) for x in random_folder_files(root)},expected)
            self.assertEqual(folder_files(root),['corte.wav'])
            show=dict(folder=str(root),folder_mode='random')
            def choose_audio_pool(choices):
                self.assertEqual({Path(x) for x in choices},expected)
                return str(Path('uno/dos/corte.wav'))
            self.assertEqual(media(show,4,choose=choose_audio_pool),((AUDIO,str(root/'uno/dos/corte.wav')),None))
            show.update(folder_mode='ordered',folder_order=['corte.wav'])
            self.assertEqual(media(show,0),((AUDIO,str(root/'corte.wav')),None))
            self.assertIsNone(media(show,1)[0])

    def test_paused_program_has_no_pass_or_download_until_enabled(self):
        from datetime import datetime
        from enlatados import due, settings, upcoming_downloads
        now = datetime(2026,12,14,12)
        at = datetime(2026,12,14,12,1)
        row = dict(id='show',name='H Show',podcast='https://example.test/podcast',podcast_download=True,
                   schedule_groups=[dict(weekdays=[1],hours='12',minutes='01',seconds='0')])
        for state in (None, False, True):
            show = dict(row) if state is None else dict(row,enabled=state)
            cfg = settings({'programmes':[show]})
            self.assertEqual(bool(due(cfg,[at],at)), state is not False)
            self.assertEqual(bool(list(upcoming_downloads(cfg,now,at))), state is not False)
            self.assertEqual(show['schedule_groups'],row['schedule_groups'])

    def test_same_relative_filename_uses_fresh_contents_without_shifting_missing_slot(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from enlatados import media
        with TemporaryDirectory() as folder:
            root = Path(folder)
            first, later = root/'lunes 1.wav', root/'lunes 2.wav'
            first.write_bytes(b'semana uno'); later.touch()
            show = dict(folder=folder,folder_mode='ordered',folder_order=[first.name,later.name])
            self.assertEqual(Path(media(show,0)[0][1]).read_bytes(),b'semana uno')
            downloaded = root/'download.tmp'; downloaded.write_bytes(b'semana dos'); downloaded.replace(first)
            self.assertEqual(Path(media(show,0)[0][1]).read_bytes(),b'semana dos')
            first.rename(root/'lunes nuevo.wav')
            self.assertIsNone(media(show,0)[0])
            self.assertEqual(Path(media(show,1)[0][1]).name,later.name)

    def test_specific_and_annual_dates_do_not_change_weekly_positions(self):
        from datetime import datetime
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from enlatados import due, media, positions, settings, upcoming_downloads
        with TemporaryDirectory() as folder:
            root = Path(folder)
            names = ['lunes 1.wav','lunes 2.wav','especial anual.wav','especial de este año.wav']
            for name in names:
                (root/name).touch()
            show = dict(id='h',name='H Show',folder=folder,folder_mode='ordered',folder_order=names[:2],
                        schedule_groups=[dict(weekdays=[1],hours='12',minutes='0,30',seconds='0')],
                        dated_schedule_groups=[dict(date='12-14',folder=folder,folder_file=names[2],hours='12',minutes='30',seconds='0'),
                                               dict(date='2026-12-14',folder=folder,folder_file=names[3],hours='12',minutes='30',seconds='0')])
            stamps = [datetime(2026,12,14,12,30), datetime(2026,12,21,12,30), datetime(2027,12,14,12,30)]
            runs = due(settings({'programmes':[show]}),stamps+[stamps[0]],stamps[-1])
            self.assertEqual(len(runs),3)
            self.assertEqual([Path(media(row,slot)[0][1]).name for _,row,slot in runs], [names[3],names[1],names[2]])
            self.assertEqual(len(positions(show)),2)
            self.assertIsNone(media(show,dict(runs[0][2],folder_file='../../outside.wav'))[0])
            rss = dict(id='rss',name='Solo fecha',podcast='https://example.test/show.rss',podcast_download=True,
                       dated_schedule_groups=[dict(date='02-29',hours='12',minutes='30',seconds='0')])
            cfg = settings({'programmes':[rss]})
            self.assertTrue(list(upcoming_downloads(cfg,datetime(2028,2,29,12),datetime(2028,2,29,13))))
            self.assertFalse(list(upcoming_downloads(cfg,datetime(2027,2,28,12),datetime(2027,2,28,13))))
