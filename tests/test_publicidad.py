import datetime as dt
import unittest
import publicidad as p

class Publicidad(unittest.TestCase):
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
            ('audio',1,'Segundo inicio'),('acción',1,'DTMF'),('audio',2,'quinta prioridad'),
            ('acción',2,'MF'),('audio',3,'primera en lista'),('cierre','02:30','MF')])
        self.assertEqual(pending,[block['actions'][2]])
        self.assertTrue(p.eligible(spots[0],dt.datetime(2026,12,15,1,59)))
        self.assertFalse(p.eligible(spots[0],dt.datetime(2026,12,15,2)))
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
