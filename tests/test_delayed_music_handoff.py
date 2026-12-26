"""A queued local pass uses the playing deck's effective fade, without its own control."""
import ast
from collections import deque
import os
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace as S
import unittest
from unittest.mock import Mock

source = ast.parse(Path('main_app.py').read_text(encoding='utf-8'))
names = {'_queued_programme_file', '_stage_queued_programme_transition', '_time_fade_args'}
nodes = [n for n in ast.walk(source) if isinstance(n, ast.FunctionDef) and n.name in names]
scope = dict(os=os, time=time, pick_random_audio_from_folder=Mock())
exec(compile(ast.Module(body=nodes, type_ignores=[]), '<programme-transition>', 'exec'), scope)


class DelayedMusicHandoffTests(unittest.TestCase):
    def setup_case(self, path='/programme/local.wav', **extra):
        deck = S(deck_num=1, _play_token=7, is_playing=True, current_track='/music.wav',
                 duration_seconds=2., first_submit_at=100., fade_parameters=(0., .15, .15))
        spare = S(deck_num=5, is_playing=False, source_id='principal_5')
        event = dict(action='Reproducir Archivo de Audio...', kind='Normal', param=path,
                     immediate=False, _wait_for_tracks=[(1, 7)], **extra)
        engine = S(player_principal=deck, principal_decks=[deck, spare],
                   immediate_music_handoff_seconds=.05, fade_settings={'overlap': 5.},
                   master_bus=S(reserve_local_source=Mock()))
        obj = S(audio_engine=engine, _pending_scheduled_events=deque([event]),
                _ordinary_overlap_track=lambda path: path == '/music.wav', _hidden_event_active=lambda: False,
                _pending_event_dispatch_blocker=lambda **_: None, _automatic_remote_busy=lambda: False,
                _event_wait_expired=lambda ev: False, _hourly_due_soon=lambda _lead: False,
                _local_hourly_next_file=lambda p: p == '/programme/local.wav',
                _hourly_pcm_release=Mock(return_value=lambda: 0.), _execute_scheduled_event=Mock())
        obj._queued_programme_file = lambda ev: scope['_queued_programme_file'](obj, ev)
        return obj, deck, spare, event

    def stage(self, obj):
        return scope['_stage_queued_programme_transition'](obj, 1, 7)

    def test_same_outgoing_fade_for_planner_bulletin_and_enlatado(self):
        for mode in ({}, {'_informativo_due': True}, {'_enlatado_show': {'id': 'test'}}):
            with self.subTest(mode=mode):
                obj, deck, spare, event = self.setup_case(**mode)
                self.assertTrue(self.stage(obj))
                obj._hourly_pcm_release.assert_called_once_with(deck, 7, spare, .15)
                dispatched, = obj._execute_scheduled_event.call_args.args
                self.assertTrue(dispatched['_crossfade_dispatch'])
                self.assertEqual(dispatched['param'], event['param'])
                self.assertFalse(obj._pending_scheduled_events)
                self.assertEqual(deck.fade_parameters, (0., .15, .15))

    def test_zero_is_an_exact_end_not_the_old_global_override(self):
        obj, deck, spare, _ = self.setup_case()
        deck.fade_parameters = (0., 0., 0.)
        self.assertTrue(self.stage(obj))
        obj._hourly_pcm_release.assert_called_once_with(deck, 7, spare, 0.)

    def test_waits_when_no_spare_or_no_clock_anchor_and_respects_special_modes(self):
        for case in ('no spare', 'no anchor', 'protected', 'overlay', 'remote', 'explicit advertising', 'explicit lock'):
            with self.subTest(case=case):
                obj, _, spare, event = self.setup_case()
                if case == 'no spare': spare.is_playing = True
                if case == 'no anchor': obj._hourly_pcm_release.return_value = None
                if case == 'protected': obj._pending_event_dispatch_blocker = lambda **_: 'locución protegida'
                if case == 'overlay': event['kind'] = 'Superpuesto'
                if case == 'remote': obj._automatic_remote_busy = lambda: True
                if case == 'explicit advertising': event.update(_publicidad=True, _publicidad_explicit_block={'sequence': ()})
                if case == 'explicit lock': event['block'] = True
                self.stage(obj)
                obj._execute_scheduled_event.assert_not_called()
                self.assertEqual(list(obj._pending_scheduled_events), [event])

    def test_delayed_ad_dispatch_carries_the_music_fade_until_first_clip_is_selected(self):
        obj, deck, spare, event = self.setup_case(_publicidad=True)
        self.assertTrue(self.stage(obj))
        obj._hourly_pcm_release.assert_not_called()
        sent, = obj._execute_scheduled_event.call_args.args
        self.assertEqual(sent['_publicidad_programme_seam'], (deck, 7, spare, .15))
        self.assertTrue(sent['_crossfade_dispatch'])

    def test_informativo_folder_keeps_one_selection_for_the_actual_dispatch(self):
        with tempfile.TemporaryDirectory() as root:
            obj, _, _, event = self.setup_case(root, _informativo_due=True, _informativo_source_kind='carpeta')
            pick = scope['pick_random_audio_from_folder']
            pick.reset_mock()
            pick.return_value = '/programme/local.wav'
            self.assertTrue(self.stage(obj))
            pick.assert_called_once_with(root)
            sent, = obj._execute_scheduled_event.call_args.args
            self.assertEqual(sent['_prepared_random_track'], pick.return_value)
            self.assertEqual(sent['param'], root)

    def test_clock_uses_shared_rule_without_repurposing_legacy_profile(self):
        old = dict(overlap=3., **{'in': 0., 'out': 0.})
        fades = dict(enabled=True, overlap=.15)
        engine = S(time_fades=old, fade_settings={}, fades_for=lambda _: fades)
        obj = S(audio_engine=engine)
        fn = scope['_time_fade_args']
        self.assertEqual(fn(obj, '/voice.wav', programme=True)['overlap'], .15)
        self.assertEqual(fn(obj, '/voice.wav')['overlap'], 0.)
        fades.update(enabled=False)
        self.assertEqual(fn(obj, '/voice.wav', programme=True)['overlap'], 0.)
        self.assertEqual(old['overlap'], 3.)
