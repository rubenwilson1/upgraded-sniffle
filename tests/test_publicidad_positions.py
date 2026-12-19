import ast
from copy import deepcopy
from datetime import datetime, timedelta
import logging
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import publicidad
from publicidad_positions import compare_preview, materialize, position_plan, snapshot_legacy


class Positions(unittest.TestCase):
    when = datetime(2026,12,24,12)
    def setUp(self):
        self.config = dict(spots=[dict(name=name,path=name+'.wav',priority=priority,
                                       windows=[dict(days=list(range(7)),start='00:00',end='00:00')], **dates)
                                  for name,priority,dates in [('B',5,{}),('A',-1,{'expires':'2026-12-24'}),('C',5,{})]],
                           block=dict(opening='open.wav', opening2='second.wav', duration_seconds=50,
                                      actions=[dict(after=2,kind='DTMF',value='1'),dict(after='closing',kind='MF',value='40')],
                                      jingles=[dict(anchor='after-position',target=2,name='Cortina',file='jingle.wav'),
                                               dict(anchor='after-tone',target='1',name='Tras tono',file='post.wav'),
                                               dict(anchor='before-tone',target='40',name='Cierre',file='close.wav'),
                                               dict(anchor='after-last-spot',target=None,name='Final',file='tail.wav')]))
    def plan(self, layout, when=None, **options):
        return position_plan(layout,when or self.when,file_exists=lambda _:True,**options)
    def ready(self, layout, plan):
        return materialize(layout,plan,jingle_path=lambda entry:entry.get('file'),tone_path=lambda a:'tone-'+a['value'])

    def test_snapshot_matches_actual_legacy_builder_at_reference_and_preserves_legacy(self):
        original=deepcopy(self.config)
        layout=snapshot_legacy(self.config,self.when)
        src=ast.parse((Path(__file__).resolve().parents[1]/'main_app.py').read_text())
        fn=next(n for n in ast.walk(src) if isinstance(n,ast.FunctionDef) and n.name=='_publicidad_build_block')
        env={'logging':logging,'__name__':__name__}
        exec(compile(ast.Module(body=[fn],type_ignores=[]),'<builder>','exec'),env)
        with patch.object(publicidad,'choose_jingle',lambda j:j.get('file')):
            previous=env[fn.name](SimpleNamespace(_publicidad_tone_wav=lambda a:'tone-'+a['value']),self.config,{},self.when)
        current=self.ready(layout,self.plan(layout))
        self.assertEqual(current['sequence'],previous['sequence'])
        self.assertEqual(current['closing'],previous['closing'])
        self.assertEqual(current['close_at'],previous['close_at'])
        self.assertEqual(self.config,original)
        self.assertEqual(layout['unassigned'],[])

    def test_expired_row_leaves_jingle_and_tone_in_fixed_slots(self):
        layout=snapshot_legacy(self.config,self.when)
        before=self.plan(layout)
        plan=self.plan(layout,self.when+timedelta(days=1))
        removed=[row for row in plan if not row['eligible']]
        self.assertEqual([(r['position'],r['kind'],r['data']['name']) for r in removed],[(3,'cuña','A')])
        self.assertEqual([(r['position'],r['kind']) for r in before],[(r['position'],r['kind']) for r in plan])
        ready=self.ready(layout,plan)
        self.assertEqual([x[1] for x in ready['sequence']],['open.wav','second.wav','jingle.wav','tone-1','post.wav','B.wav','C.wav','tail.wav'])
        self.assertEqual(ready['closing'],['close.wav','tone-40'])
        self.assertEqual(ready['close_at'],'00:50')
        preview=compare_preview(layout,self.when+timedelta(days=1),file_exists=lambda _:True)
        self.assertEqual([r['position'] for r in plan if r['eligible']],[r['position'] for r in preview if r['eligible']])

    def test_independent_move_does_not_drag_neighboring_tone_or_jingle(self):
        layout=snapshot_legacy(self.config,self.when)
        layout['body_steps'].append(layout['body_steps'].pop(0))
        ready=self.ready(layout,self.plan(layout))
        self.assertEqual([x[1] for x in ready['sequence']],['open.wav','second.wav','jingle.wav','tone-1','post.wav','B.wav','C.wav','A.wav','tail.wav'])
        self.assertEqual(ready['closing'],['close.wav','tone-40'])

    def test_no_block_does_not_emit_opening_tone_or_closing(self):
        layout=snapshot_legacy(self.config,self.when)
        for group in layout['groups']:
            group['spot']['enabled']=False
        plan=self.plan(layout)
        self.assertFalse(any(row['eligible'] for row in plan))
        self.assertIsNone(self.ready(layout,plan))

    def test_unresolved_anchor_requires_review_and_does_not_get_a_new_target(self):
        late=dict(name='Pendiente',anchor='after-position',target=20,file='late.wav')
        self.config['block']['jingles'].append(late)
        layout=snapshot_legacy(self.config,self.when)
        self.assertIn(('jingle',late),layout['unassigned'])
        self.assertTrue(all(r['data'].get('name')!='Pendiente' for r in self.plan(layout)))


if __name__=='__main__':
    unittest.main()
