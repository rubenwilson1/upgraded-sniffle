import ast
import datetime as dt
import logging
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
import publicidad as p
from publicidad_runtime import AdvertisingRuntime

class Publicidad(unittest.TestCase):
    def test_ad_playout_tags_both_jingles_and_closing_tones_without_changing_slots(self):
        played = []
        def typed(path, duration, *, kind):
            played.append((path, duration, kind))
            return len(played)
        runtime = AdvertisingRuntime(None, None, lambda: 2.0, play_window=lambda path, seconds: None,
                                     play_typed=typed)
        runtime.state = {'actual_start': 1.0, 'close_at': '00:05'}
        runtime.block = {'closing_jingles': {'closing.wav'}}
        for kind, path in [('apertura', 'opening.wav'), ('cuña', 'spot.wav'),
                           ('cierre', 'closing.wav'), ('cierre', 'tone.wav')]:
            runtime._play(kind, path)
            self.assertEqual(runtime.current, (len(played), kind))
        self.assertEqual(played, [('opening.wav', 4.0, 'apertura'), ('spot.wav', 4.0, 'cuña'),
                                  ('closing.wav', None, 'jingle'), ('tone.wav', None, 'cierre')])

    def test_immediate_ad_expires_after_its_second_unless_own_fade_started_on_time(self):
        at = dt.datetime(2026, 12, 19, 19, 0)
        event = dict(_publicidad=True, _publicidad_scheduled_at=at, immediate=True)
        self.assertFalse(p.missed_immediate_pass(event,at.replace(microsecond=999999),1.9))
        self.assertTrue(p.missed_immediate_pass(event,at+dt.timedelta(seconds=1),2.0))
        self.assertTrue(p.missed_immediate_pass(event,at-dt.timedelta(seconds=1),.1))
        self.assertFalse(p.missed_immediate_pass(dict(event,immediate=False),at+dt.timedelta(seconds=40),41.0))
        during = dict(event,_immediate_faded=True,_publicidad_ontime_fade_until=4.5)
        self.assertFalse(p.missed_immediate_pass(during,at+dt.timedelta(seconds=3),4))
        self.assertTrue(p.missed_immediate_pass(during,at+dt.timedelta(seconds=4),5))
        self.assertTrue(p.missed_immediate_pass(dict(during,_immediate_faded=False),at+dt.timedelta(seconds=3),4))

    def test_block_duration_is_independent_and_preserves_older_closing(self):
        self.assertIsNone(p.block_closing_time({'actions': []}))
        self.assertEqual(p.block_closing_time({'duration_seconds': 75, 'actions': []}), '01:15')
        existing = {'actions': [{'after':'closing', 'time':'04:00'}, {'after':'closing', 'time':'03:30'}]}
        self.assertEqual(p.block_closing_time(existing), '03:30')
        self.assertEqual(p.block_closing_time(dict(existing, duration_seconds=60)), '01:00')
        self.assertEqual(p.block_closing_time(dict(existing, duration_seconds=0)), '03:30')

    def test_prepare_first_track_but_count_from_first_audio_and_close_once(self):
        now = dt.datetime(2026,12,18,22,55)
        time = [110.]
        prepare, play, stop = [], [], []
        def start(path):
            play.append(path)
            return len(play)
        def clip(path, length):
            prepare.append((path, length))
            return start(path)
        runtime = AdvertisingRuntime(start, stop.append, lambda: time[0], play_window=clip)
        runtime.offer({'name':'Bloque'}, {'sequence':[('cuña','primera.wav')], 'close_at':'00:01', 'closing':['tono.wav']})
        self.assertTrue(runtime.trigger(p.PLAY_ADVERTISING, now, hourly_voice=False, exclusions={}))
        self.assertEqual(prepare, [('primera.wav', 1)])
        time[0] = 119.
        runtime.timer(now)
        self.assertEqual(play, ['primera.wav'])
        time[0] = 119.08
        runtime.started(1, 119.)  # delivery is delayed, but the first audio anchors the deadline
        time[0] = 119.99
        runtime.timer(now)
        self.assertEqual(stop, [])
        time[0] = 120.
        runtime.timer(now)
        runtime.timer(now)
        self.assertEqual(play, ['primera.wav','tono.wav'])
        self.assertEqual(stop, [1])
    def test_natural_end_runs_closing_once_only_after_a_spot_aired(self):
        now = dt.datetime(2026, 12, 19, 18)
        for spot_aired in (True, False):
            with self.subTest(spot_aired=spot_aired):
                heard, interruptions, completed = [], [], []
                def play(path):
                    heard.append(path)
                    return len(heard)
                runtime = AdvertisingRuntime(play, interruptions.append, lambda: 7,
                                             completed=lambda *_: completed.append(True))
                runtime.offer({'name':'Bloque'}, {'sequence':[('apertura','jingle.wav'), ('cuña','cuña.wav')],
                                                  'close_at':None, 'closing':['tono.wav', 'salida.wav']})
                self.assertTrue(runtime.trigger(p.PLAY_ADVERTISING, now, hourly_voice=False, exclusions={}))
                while runtime.current:
                    token, kind = runtime.current
                    if kind != 'cuña' or spot_aired:
                        runtime.started(token)
                    runtime.finished(token, now)
                self.assertFalse(runtime.timer(now))
                self.assertEqual(heard, ['jingle.wav', 'cuña.wav'] + (['tono.wav', 'salida.wav'] if spot_aired else []))
                self.assertEqual(interruptions, [])
                self.assertEqual(completed, [True])

    def test_pending_selection_only_picks_live_publicidad_without_mutating_queue(self):
        now = dt.datetime(2026, 12, 18, 12, 0)
        unrelated = {'name': 'Informativo', '_queued_at': 1}
        disabled = {'name': 'Desactivada', '_publicidad': True, 'disabled': True, '_queued_at': 2}
        expired = {'name': 'Vencida', '_publicidad': True, '_queued_at': 3}
        chosen = {'name': 'Pendiente más antigua', '_publicidad': True, '_queued_at': 4}
        later = {'name': 'Más reciente', '_publicidad': True, '_queued_at': 5}
        queue = [unrelated, disabled, expired, later, chosen]
        self.assertIs(p.first_pending_publicidad(queue, now=now, exclusions={}, expired=lambda ev: ev is expired), chosen)
        self.assertEqual(queue, [unrelated, disabled, expired, later, chosen])
        self.assertIsNone(p.first_pending_publicidad(queue, now=now, exclusions={'hours': [12]}, expired=lambda ev: False))

    def test_priority_and_visible_positions(self):
        now=dt.datetime(2026,12,14,23,58)
        window=dict(days=[0],start='22:00',end='02:00')
        def spot(name,priority,**kw): return dict(name=name,path=name+'.wav',priority=priority,windows=[window],**kw)
        spots=[spot('primera en lista',1),spot('fuera por fecha',99,expires='2026-12-13'),
               spot('quinta prioridad',5,starts='2026-12-14')]
        block=dict(opening='start.wav',opening2='second.wav',actions=[dict(kind='DTMF',value='12',after=1),
                 dict(kind='MF',value='55',after=2),dict(kind='DTMF',value='3',after=8),
                 dict(kind='MF',value='42',after='closing',time='02:30')])
        steps, pending=p.preview(block,spots,now)
        self.assertEqual([(x[0],x[1],x[2]) for x in steps],[('audio',0,'Jingle de inicio'),
            ('audio',1,'Segundo inicio'),('acción',1,'DTMF'),('audio',2,'primera en lista'),
            ('acción',2,'MF'),('audio',3,'quinta prioridad'),('cierre','02:30','MF')])
        self.assertEqual(pending,[block['actions'][2]])
        self.assertTrue(p.eligible(spots[0],dt.datetime(2026,12,15,1,59)))
        self.assertFalse(p.eligible(spots[0],dt.datetime(2026,12,15,2)))
    def test_low_priority_number_first_preserves_saved_values_and_ties(self):
        now = dt.datetime(2026, 12, 19, 18, 0)
        slots = dict(days=[now.weekday()], hours=[18], minutes=[0])
        def spot(name, **fields):
            return dict(name=name, path=name + '.wav', scheduled_slots=slots, **fields)
        rows = [spot('dos', priority=2), spot('cero guardado', priority=0),
                spot('cero predeterminado'), spot('uno', priority=1),
                spot('vencida', priority=0, expires='2026-12-18')]
        saved = [dict(row) for row in rows]
        order = ['cero guardado', 'cero predeterminado', 'uno', 'dos']
        self.assertEqual([row['name'] for row in p.expand_spots(rows, now, scheduled_at=now)], order)
        self.assertEqual([step[2] for step in p.preview({}, rows, now)[0]], order)
        self.assertEqual(rows, saved)

    def test_new_spot_uses_the_scheduled_pass_even_when_playback_is_late(self):
        spot = dict(name='Cuña del :25', path='cuña.wav',
                    scheduled_slots={'days': [3], 'hours': [17], 'minutes': [25]},
                    windows=[dict(days=[3], start='17:25', end='17:26')])
        scheduled = dt.datetime(2026, 12, 17, 17, 25, 5)
        later = scheduled + dt.timedelta(minutes=30)
        self.assertEqual(p.expand_spots([spot], later, scheduled_at=scheduled), [spot])
        self.assertEqual(p.expand_spots([spot], later, scheduled_at=later), [])
        self.assertEqual(p.expand_spots([spot], later), [])
        self.assertFalse(p.eligible(dict(spot, expires='2026-12-16'), later, scheduled_at=scheduled))
        self.assertTrue(p.preview({}, [spot], scheduled)[0])
        self.assertFalse(p.preview({}, [spot], later)[0])

    def test_unified_jingles_keep_saved_order_and_allow_file_or_folder_in_any_position(self):
        src = ast.parse((Path(__file__).resolve().parents[1]/'main_app.py').read_text(encoding='utf-8'))
        fn = next(n for n in ast.walk(src) if isinstance(n,ast.FunctionDef) and n.name=='_publicidad_build_block')
        env = {'logging':logging, '__name__':__name__}
        exec(compile(ast.Module(body=[fn],type_ignores=[]),'<test publicidad>','exec'),env)
        build = env[fn.name]
        w = SimpleNamespace(_publicidad_tone_wav=lambda a:'tone-'+a['value'])
        now = dt.datetime(2026,12,14,9,0)
        spots = [dict(name='Uno',path='spot1.wav',windows=[dict(days=[0],start='00:00',end='00:00')]),
                 dict(name='Dos',path='spot2.wav',windows=[dict(days=[0],start='00:00',end='00:00')])]
        spec = dict(opening='old-first.wav',opening2='old-second.wav',actions=[dict(kind='DTMF',value='71',after=2)],jingles=[])
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for name in ('open','pre','post','saved','folder'):
                folder=root/name
                folder.mkdir()
                (folder/(name+'.wav')).touch()
            spec['jingles'].extend([
                dict(name='Guardado por carpeta',anchor='opening',target=None,folders=[str(root/'open')]),
                dict(name='Ancla guardada inactiva en posición 1',anchor='after-position',target=1,folders=[str(root/'saved')]),
                dict(name='Después del tono',anchor='after-tone',target='71',folders=[str(root/'post')]),
            ])
            old = build(w,dict(spots=spots,block=spec),{},now)
            self.assertEqual([(kind,Path(path).name) for kind,path in old['sequence']],
                [('jingle','open.wav'),('apertura','old-first.wav'),('apertura','old-second.wav'),
                 ('cuña','spot1.wav'),('tono','tone-71'),('jingle','post.wav'),('cuña','spot2.wav')])
            spec['jingles'].extend([
                dict(name='Fijo antes de posición 2',anchor='before-position',target=2,file=str(root/'pre/pre.wav')),
                dict(name='Carpeta después de posición 1',anchor='after-position',target=1,includes_legacy_second=True,folders=[str(root/'folder')]),
            ])
            plan = build(w,dict(spots=spots,block=spec),{},now)
            self.assertEqual([Path(path).name for _,path in plan['sequence']],
                ['open.wav','old-first.wav','old-second.wav','folder.wav','pre.wav','spot1.wav','tone-71','post.wav','spot2.wav'])
            spec['actions'].insert(0, dict(kind='DTMF',value='45',after=1))
            spec['jingles'].append(dict(name='Tras tono de posición 1',anchor='after-tone',target='45',file=str(root/'saved/saved.wav')))
            plan = build(w,dict(spots=spots,block=spec),{},now)
            self.assertEqual([Path(path).name for _,path in plan['sequence']],
                ['open.wav','old-first.wav','old-second.wav','folder.wav','tone-45','saved.wav',
                 'pre.wav','spot1.wav','tone-71','post.wav','spot2.wav'])
            steps, pending = p.preview(spec,spots,now)
            self.assertFalse(pending)
            self.assertEqual([line[2] for line in steps if line[0]=='jingle'],
                ['Guardado por carpeta','Carpeta después de posición 1','Tras tono de posición 1','Fijo antes de posición 2','Después del tono'])

    def test_empty_block_has_no_actions(self):
        block=dict(opening='start.wav',actions=[dict(kind='DTMF',value='A',after=1)])
        self.assertEqual(p.preview(block,[],dt.datetime(2026,12,14)),([],block['actions']))

    def test_start_choice_never_bypasses_hourly_announcement(self):
        self.assertEqual(p.first_action({'immediate':True},hourly_voice=True,busy=True),
                         'Espera a que termine la locución horaria')
        self.assertEqual(p.first_action({'immediate':True},busy=True),'Inicio inmediato')
        self.assertEqual(p.first_action({},busy=True),'Espera a que termine lo que está sonando')

    def test_closing_clock_uses_actual_playback_start_not_scheduled_time(self):
        self.assertIsNone(p.closing_timer('02:30',actual_start=None,monotonic_now=900))
        self.assertEqual(p.closing_timer('02:30',actual_start=910,monotonic_now=910),150)
        self.assertEqual(p.closing_timer('02:30',actual_start=910,monotonic_now=1059.5),.5)
        self.assertEqual(p.closing_timer('02:30',actual_start=910,monotonic_now=1061),0)
        self.assertIsNone(p.closing_timer('',actual_start=910,monotonic_now=1061))

    def test_expiry_cuts_active_spot_then_emits_actions_once_in_configured_order(self):
        closing = [dict(kind='MF',value='55',after='closing',time='02:30'),
                   dict(kind='DTMF',value='12',after='closing',time='02:30')]
        block={'actions': closing + [dict(kind='MF',value='25',after='closing',time='03:00')]}
        def at(now, playing='cuña', fired=()):
            return p.clip_for_timed_close(block, actual_start=910, monotonic_now=now,
                                          active_kind=playing, fired=fired)
        self.assertEqual(at(1059.999),(False,[]))
        cut, actions = at(1060)
        self.assertTrue(cut)
        self.assertEqual(actions,list(enumerate(closing)))
        self.assertEqual(at(1060, fired={i for i,_ in actions}),(False,[]))
        self.assertEqual(at(1060, playing='informativo'),(False,list(enumerate(closing))))
        self.assertEqual(at(1090, fired={0,1}),(True,[(2,block['actions'][2])]))

    def test_filler_bound_to_blocks_never_falls_back_to_other_music(self):
        saturday=dt.datetime(2026,12,19,14,0)  # sábado, weekday 5
        latin=dict(name='Latino',folders=['latin'],blocks=['Bloque 14'],windows=[dict(days=[5],start='00:00',end='23:59')])
        other=dict(name='Variado',folders=['mix'],windows=[dict(days=[0],start='00:00',end='23:59')])
        fillers=[latin,other]
        self.assertEqual(p.filler_folders(fillers,saturday,'Bloque 14'),['latin'])
        self.assertEqual(p.filler_folders(fillers,saturday,'Bloque 20'),[])
        self.assertEqual(p.filler_folders(fillers,saturday,None),[])
        tracks=lambda d:{'latin':['l1','l2'],'mix':['m1']}.get(d,[])
        def decide(block):
            return p.choose_filler(fillers,saturday,block=block,actual_start=10,monotonic_now=100,close_at='02:00',
                                   spots_remaining=False,spots_completed=1,previous=None,list_tracks=tracks,choose=lambda x:x[0])
        self.assertEqual(decide('Bloque 14'),('l1',30))
        self.assertIsNone(decide('Bloque 20'))
        self.assertIsNone(decide(None))

    def test_filler_dates_combine_with_slots_and_blocks(self):
        xmas=dict(name='Navidad',folders=['navidad'],dates=['12-24','2026-12-31'],blocks=['Bloque 14'],
                  windows=[dict(days=[0,1,2,3,4,5,6],start='00:00',end='23:59')])
        usual=dict(name='Normal',folders=['normal'],windows=[dict(days=[0,1,2,3,4,5,6],start='00:00',end='23:59')])
        eve=dt.datetime(2027,12,24,14,0)  # cada año por MM-DD
        nye=dt.datetime(2026,12,31,14,0)
        plain=dt.datetime(2026,12,23,14,0)
        self.assertEqual(p.filler_folders([xmas,usual],eve,'Bloque 14'),['navidad','normal'])
        self.assertEqual(p.filler_folders([xmas,usual],nye,'Bloque 14'),['navidad','normal'])
        self.assertEqual(p.filler_folders([xmas,usual],plain,'Bloque 14'),['normal'])
        self.assertEqual(p.filler_folders([xmas],eve,'Bloque 20'),[])
        self.assertEqual(p.filler_folders([xmas],dt.datetime(2027,12,31,14,0),'Bloque 14'),[])  # AAAA-MM-DD exacta solo ese año
        always=dict(name='Siempre',folders=['x'])  # sin franjas ni fechas ni bloques
        self.assertEqual(p.filler_folders([always],plain),['x'])

    def test_general_filler_is_only_the_fallback_when_none_applies(self):
        sat=dt.datetime(2026,12,19,14,0)
        latin=dict(name='Latino',folders=['latin'],blocks=['Bloque 14'],windows=[dict(days=[5],start='00:00',end='23:59')])
        self.assertEqual(p.filler_folders([latin],sat,'Bloque 14',['general']),['latin'])
        self.assertEqual(p.filler_folders([latin],sat,'Bloque 20',['general']),['general'])
        self.assertEqual(p.filler_folders([latin],sat,'Bloque 20',[]),[])
        tracks=lambda d:{'latin':['l1'],'general':['g1']}.get(d,[])
        def decide(block,general):
            return p.choose_filler([latin],sat,block=block,general=general,actual_start=10,monotonic_now=100,close_at='02:00',
                                   spots_remaining=False,spots_completed=1,previous=None,list_tracks=tracks,choose=lambda x:x[0])
        self.assertEqual(decide('Bloque 14',['general']),('l1',30))
        self.assertEqual(decide('Bloque 20',['general']),('g1',30))
        self.assertIsNone(decide('Bloque 20',[]))
        self.assertEqual(p.filler_sync([dict(name='Bloque 20',days='6',time='14:00:00')],[latin],['general']),
                         ['Bloque 20, sábado 14:00:00: relleno general (general)'])

    def test_several_folders_in_one_filler_are_pooled(self):
        now=dt.datetime(2026,12,19,14,0)
        f=[dict(name='Latino',folders=['a','b'],windows=[dict(days=[5],start='00:00',end='23:59')])]
        got=p.choose_filler(f,now,actual_start=10,monotonic_now=100,close_at='02:00',spots_remaining=False,spots_completed=1,
                            previous='a1',list_tracks=lambda d:{'a':['a1'],'b':['b1']}[d],choose=lambda x:x[0])
        self.assertEqual(got,('b1',30))

    def test_fillers_choose_from_current_folders_only_and_yield_at_closing(self):
        f=[dict(folders=['night'],windows=[dict(days=[0],start='22:00',end='02:00')]),
           dict(folders=['morning'],windows=[dict(days=[1],start='02:00',end='12:00')])]
        def decide(wall, t, remaining=False, **state):
            return p.choose_filler(f,wall,actual_start=10,monotonic_now=t,close_at='02:00',
                                   spots_remaining=remaining, spots_completed=state.pop('spots_completed',1), previous='n1', **state,
                                   list_tracks=lambda d:['n1','n2'] if d=='night' else ['m1'], choose=lambda x:x[0])
        self.assertEqual(decide(dt.datetime(2026,12,15,1,59),100),('n2',30))
        self.assertEqual(decide(dt.datetime(2026,12,15,2),110),('m1',20))
        self.assertIsNone(decide(dt.datetime(2026,12,15,2),110,True))
        boundary = dt.datetime(2026,12,15,2)
        self.assertIsNone(decide(boundary,110,spot_playing=True))
        self.assertIsNone(decide(boundary,110,position_actions_pending=True))
        self.assertIsNone(decide(boundary,110,spots_completed=0))
        self.assertEqual(decide(boundary,110,spot_playing=False,position_actions_pending=False),('m1',20))
        self.assertIsNone(decide(dt.datetime(2026,12,15,2),130))
        self.assertIsNone(decide(dt.datetime(2026,12,15,18),110))
        b={'actions':[dict(after='closing',time='02:00',kind='MF',value='1')]}
        self.assertTrue(p.clip_for_timed_close(b,actual_start=10,monotonic_now=130,active_kind='relleno',fired=set())[0])

    def test_publicidad_does_not_change_playlist_and_keeps_start_modes(self):
        self.assertEqual(p.first_action({'immediate':True}, playlist_playing=True),'Inicio inmediato')
        self.assertEqual(p.first_action({}, playlist_playing=True),'Espera a que termine lo que está sonando')
        self.assertEqual(p.first_action({'immediate':True}, playlist_playing=True,hourly_voice=True),
                         'Espera a que termine la locución horaria')

        original=['Canción que suena', 'Siguiente canción']
        b={'opening':'cabecera.wav','opening2':'segundo.wav',
           'actions':[{'kind':'DTMF','value':'4','after':1}]}
        spots=[dict(name='Mi cuña',path='cuña.wav',windows=[dict(days=[0],start='08:00',end='20:00')])]
        result=p.preview_hidden_playlist(original,b,spots,dt.datetime(2026,12,14,12))
        self.assertEqual(result['visible_playlist'],tuple(original))
        self.assertEqual(original,['Canción que suena', 'Siguiente canción'])
        self.assertEqual([item[0] for item in result['publicidad']],['audio','audio','acción','audio'])

    def test_hidden_block_descriptor_matches_scheduler(self):
        import native_scheduler
        when=dt.datetime(2026,12,14,12)
        for mode in (True,False):
            value=p.hidden_event(dict(name='Pausa',time='12:00:00',days='1',immediate=mode),'test.m3u')
            self.assertEqual(native_scheduler.due_events([value],when),[value])
            self.assertIs(value['immediate'],mode)
            self.assertIs(value['m3u_principal'],False)
            self.assertEqual(value['kind'],'Normal')

    def test_excluded_weekdays_and_dates_do_not_play_any_ads(self):
        spot=dict(name='Cuña',path='cuña.wav',windows=[dict(days=list(range(7)),start='08:00',end='20:00')])
        b=dict(opening='jingle.wav',exclusions=dict(days=[0],dates=['2026-12-17'],hours=[13]))
        self.assertEqual(p.preview(b,[spot],dt.datetime(2026,12,18,13,59)),([],[]))
        for day in (14,17):
            self.assertEqual(p.preview(b,[spot],dt.datetime(2026,12,day,12)),([],[]))
        self.assertEqual(len(p.preview(b,[spot],dt.datetime(2026,12,18,12))[0]),2)

    def test_excluded_immediate_pass_does_not_become_pending(self):
        rows=[dict(name='Excluido',immediate=True,days='1',time='13:59:59'),
              dict(name='Permitido',immediate=False,days='1',time='14:00:00')]
        first=dt.datetime(2026,12,14,13,59,59);second=dt.datetime(2026,12,14,14)
        queued=p.eligible_schedules(rows,first,{'hours':[13]})
        self.assertEqual(queued,[])
        queued.extend(p.eligible_schedules(rows,second,{'hours':[13]}))
        self.assertEqual([x['name'] for x in queued],['Permitido'])

    def test_detector_routes_only_advertising_and_leaves_pending_events_untouched(self):
        when=dt.datetime(2026,12,14,12)
        ads=[{'id':'ads1'}]; events=[{'id':'news1'}]; visible=['track1']
        req=lambda action, active=False, cfg={}:p.detector_ad_request(action,ads,hourly_voice=active,now=when,exclusions=cfg)
        self.assertEqual(req(p.PLAY_ADVERTISING),('bloque de publicidad pendiente',ads[0]))
        self.assertEqual(req('Ejecutar eventos pendientes'),('otra acción',None))
        self.assertEqual(req(p.PLAY_ADVERTISING,True),('locución horaria en curso',None))
        self.assertEqual(req(p.PLAY_ADVERTISING,cfg={'hours':[12]}),('publicidad excluida',None))
        self.assertEqual(events,[{'id':'news1'}]); self.assertEqual(visible,['track1']); self.assertEqual(len(ads),1)

    def test_detector_never_starts_an_unscheduled_block_or_breaks_relay(self):
        when=dt.datetime(2026,12,14,12)
        for voice in (False,True):
            decision=p.detector_ad_request(p.PLAY_ADVERTISING, [], hourly_voice=voice,now=when,exclusions={})
            self.assertEqual(decision,('sin bloque de publicidad pendiente',None))

    def test_delayed_wait_is_maximum_from_due_time_not_a_minimum_delay(self):
        when=dt.datetime(2026,12,14,12)
        cfg=dict(name='Retardado',days='1',time='12:00:00',wait_minutes=1,wait_seconds=5)
        def selection(age):
            return p.detector_ad_request(p.PLAY_ADVERTISING,[cfg],hourly_voice=False,now=when,
                                         exclusions={},elapsed=lambda block:age)[1]
        self.assertIs(selection(0),cfg)
        self.assertIs(selection(64.999),cfg)
        self.assertIsNone(selection(65))
        self.assertFalse(p.wait_expired({'wait_minutes':0},100000))
        self.assertEqual(p.hidden_event(cfg,'test.m3u')['wait_seconds'],5)
        self.assertEqual(p.hidden_event(dict(cfg,immediate=True),'test.m3u')['wait_seconds'],0)

    def test_filler_uses_as_many_tracks_as_fit_and_timer_wins_on_boundary(self):
        wall=dt.datetime(2026,12,14,12)
        pfs=[dict(folders=['music'],windows=[dict(days=[0],start='00:00',end='00:00')])]
        def initial(): return dict(actual_start=100, close_at='01:00', spots_completed=2)
        def run(state,t,kind=None,end=False):
            return p.filler_handoff(state,pfs,wall,monotonic_now=t,active_kind=kind,natural_end=end,
                                    list_tracks=lambda _:['a','b','c'],choose=lambda items:items[0])
        st=initial()
        self.assertEqual(run(st,120),('play',('a',40)))
        self.assertEqual(run(st,122,'relleno'),('continue',38))
        self.assertEqual(run(st,130,'relleno',True),('play',('b',30)))
        self.assertEqual(run(st,140,'relleno',True),('play',('a',20)))
        self.assertEqual(run(st,150,'relleno',True),('play',('b',10)))
        self.assertEqual(run(st,160,'relleno',True),('close',{'cut_filler':False}))
        self.assertEqual(run(st,160,'relleno',True),('none',None))
        self.assertEqual(run(initial(),160,'relleno'),('close',{'cut_filler':True}))
        self.assertEqual(p.filler_handoff(initial(),[],wall,monotonic_now=152),('wait',8))

    def test_unlimited_jingles_use_explicit_anchors_without_stealing_tones(self):
        entries=[dict(name=str(i),folders=['j'],anchor='after-position',target=2) for i in range(30)]
        entries += [dict(name='last',folders=['j'],anchor='after-last-spot',target=None),
                    dict(name='before',folders=['j'],anchor='before-tone',target='t1'),
                    dict(name='missing',folders=['j'],anchor='after-tone',target='missing')]
        placed,bad=p.jingle_placement(entries,positions=[1,2],actions=['t1'])
        self.assertEqual(placed[('after-position',2)],entries[:30])
        self.assertEqual(placed['before-tone','t1'][0]['name'],'before')
        self.assertEqual(bad,[entries[-1]])
        self.assertEqual(p.choose_jingle(entries[0],list_tracks=lambda f:['a','b'],choose=lambda v:v[-1]),'b')

    def test_timed_closing_fade_options_keep_hourly_voice_protected(self):
        def state(t,policy='end_at_zero',hourly=False):
            return p.timed_closing_handoff(remaining=t,fade_seconds=.25,fade_policy=policy,hourly_active=hourly)
        self.assertEqual(state(.30),dict(fade=False,tone=False,held_by_hourly=False))
        self.assertEqual(state(.25),dict(fade=True,tone=False,held_by_hourly=False))
        self.assertEqual(state(0),dict(fade=True,tone=True,held_by_hourly=False))
        self.assertEqual(state(0,hourly=True),dict(fade=True,tone=False,held_by_hourly=True))
        self.assertEqual(state(0,'start_at_zero'),dict(fade=True,tone=False,held_by_hourly=False))
        self.assertEqual(state(-.25,'start_at_zero'),dict(fade=True,tone=True,held_by_hourly=False))

    def test_one_folder_spot_per_occurrence_rotates_through_the_whole_folder(self):
        import json
        now=dt.datetime(2026,12,14,12)
        w=[dict(days=[0],start='00:00',end='00:00')]
        folder=dict(id='news-ads',name='folder',path='local',windows=w,priority=3,kind='folder',quantity=8)
        spots=[dict(name='single',path='solo.wav',windows=w,priority=1),folder]
        block={'actions':[dict(kind='DTMF',value='11',after=2)]}
        rotation={}
        library=lambda _: ['a','b','b','c']
        sample=lambda items,k:list(reversed(items))[:k]
        got=[]
        for i in range(4):
            ordered,_=p.preview(block,spots,now,list_tracks=library,sample=sample,rotation=rotation)
            picked=p.expand_spots(spots,now,list_tracks=library,sample=sample,rotation=rotation)
            self.assertEqual([x[3] for x in ordered if x[0]=='audio'],['solo.wav',picked[1]['path']])
            self.assertEqual(ordered[-1],('acción',2,'DTMF','11'))
            got.append(picked[1]['path'])
            rotation=json.loads(json.dumps(rotation))
        self.assertEqual(got,['c','b','a','c'])
        self.assertEqual([x['path'] for x in p.expand_spots(spots,now,list_tracks=lambda _:[])],['solo.wav'])
