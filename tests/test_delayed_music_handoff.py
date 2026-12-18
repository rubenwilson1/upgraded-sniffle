import ast
from collections import deque
from pathlib import Path
from types import SimpleNamespace as S
import unittest


source = ast.parse(Path('main_app.py').read_text(encoding='utf-8'))
node = next(n for n in ast.walk(source) if isinstance(n, ast.FunctionDef) and n.name == '_sync_delayed_music_handoff')
scope = {}
exec(compile(ast.Module(body=[node], type_ignores=[]), '<planner-handoff>', 'exec'), scope)
sync = scope['_sync_delayed_music_handoff']


class DelayedMusicHandoffTests(unittest.TestCase):
    def setup_case(self, **kw):
        deck = S(deck_num=1, _play_token=7, is_playing=True, current_track='music.wav', fade_parameters=(.25, 5., 5.))
        event = dict(action='Reproducir Archivo de Audio...', kind='Normal', immediate=False,
                     param='next.wav', _wait_for_tracks=[(1, 7)], **kw)
        engine = S(player_principal=deck, immediate_music_handoff_seconds=.05)
        obj = S(audio_engine=engine, _pending_scheduled_events=deque([event]),
                _ordinary_overlap_track=lambda path: path in ('music.wav','next.wav'),
                _pending_event_dispatch_blocker=lambda **_: None)
        return obj, deck, event

    def test_sets_music_fade_only_and_preserves_the_queue(self):
        obj, deck, event = self.setup_case()
        sync(obj)
        sync(obj)
        self.assertEqual(deck.fade_parameters, (.25,.05,.05))
        self.assertEqual(list(obj._pending_scheduled_events), [event])
        self.assertEqual(event['_wait_for_tracks'], [(1,7)])
        self.assertFalse(event['immediate'])
        obj._pending_scheduled_events.clear()
        sync(obj)
        self.assertEqual(deck.fade_parameters, (.25,5.,5.))

    def test_never_increases_existing_overlap_or_changes_new_playback(self):
        obj, deck, _ = self.setup_case()
        deck.fade_parameters = (.25,5.,.03)
        sync(obj)
        self.assertEqual(deck.fade_parameters, (.25,.05,.03))
        deck._play_token = 8
        deck.fade_parameters = (0.,.5,.5)
        sync(obj)
        self.assertEqual(deck.fade_parameters, (0.,.5,.5))

    def test_immediate_and_protected_and_special_routes_keep_their_fade(self):
        for change in ({'immediate':True}, {'kind':'Superpuesto'}, {'param':'playlist.m3u'}, {'_publicidad':True}):
            with self.subTest(change=change):
                obj, deck, event = self.setup_case()
                event.update(change)
                sync(obj)
                self.assertEqual(deck.fade_parameters, (.25,5.,5.))
        obj, deck, _ = self.setup_case()
        obj._pending_event_dispatch_blocker = lambda **_: 'locución horaria protegida'
        sync(obj)
        self.assertEqual(deck.fade_parameters, (.25,5.,5.))
