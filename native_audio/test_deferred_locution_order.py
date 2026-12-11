import datetime
import os
import sys
from pathlib import Path
import tempfile
from types import SimpleNamespace as NS, MethodType
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from test_finish_dispatches_pending_event import NS as EXTRACT_GLOBALS, extract, make_self


class DeferredLocutionOrder(unittest.TestCase):
    def setUp(self):
        g = dict(EXTRACT_GLOBALS, os=os)
        for name in ('_on_deck_track_finished', '_pending_event_dispatch_blocker', '_hidden_event_active',
                     '_finish_deferred_hourly_announcement', '_find_time_announcement', '_time_announcement_names'):
            exec(extract(name), g)
        self.g = g
        make_self.blocker_fn = g['_pending_event_dispatch_blocker']
        make_self.hidden_fn = g['_hidden_event_active']

    def run_case(self, with_tok, file_present=True):
        obj, calls = make_self()
        deck = obj.audio_engine.principal_decks[1]
        obj.audio_engine.player_principal = deck
        obj.audio_engine.time_announcement_format = 12
        obj._TIME_ANNOUNCEMENT_EXTENSIONS = ('.mp3', '.wav')
        obj._time_announcement_names = MethodType(self.g['_time_announcement_names'], obj)
        obj._finish_deferred_hourly_announcement = MethodType(self.g['_finish_deferred_hourly_announcement'], obj)
        scheduled = datetime.datetime(2026, 12, 12, 0, 0)
        state = []
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder)/'h00m00.mp3'
            if file_present:
                file.write_bytes(b'fixture: no audio decoded')
            def lookup(when=scheduled):
                self.assertEqual(when, scheduled)
                path = self.g['_find_time_announcement'](obj, when, folder)
                state.append(('lookup', Path(path).name if path else None))
                if path:
                    deck._play_token += 1
                    deck.is_playing = True
                    obj._automatic_time_playback = (deck, deck._play_token)
                return bool(path)
            def dispatch(event):
                state.append(('bulletin',event['name']))
                deck._play_token += 1
                deck.is_playing = True
            obj._execute_scheduled_event = dispatch
            obj._start_automatic_hourly_announcement = lookup
            if with_tok:
                # State actually recorded at :00: bulletin waits on the active tok generation.
                obj._deferred_hourly_announcement = (deck, deck._play_token)
                obj._deferred_hourly_time = scheduled
                obj._automatic_time_playback = (deck, deck._play_token)
            else:
                lookup()
            if not with_tok and not file_present:
                return state
            obj._pending_scheduled_events[0]['_wait_for_tracks'] = [(deck.deck_num, deck._play_token)]
            deck.is_playing = False
            self.g['_on_deck_track_finished'](obj, deck.deck_num, deck._play_token)
            if with_tok and file_present and state == [('lookup','h00m00.mp3')]:
                deck.is_playing = False
                self.g['_on_deck_track_finished'](obj, deck.deck_num, deck._play_token)
            if with_tok and obj._deferred_hourly_announcement:
                obj._finish_deferred_hourly_announcement()
            return state

    def test_with_tok_resolves_known_file_before_bulletin(self):
        self.assertEqual(self.run_case(True), [('lookup','h00m00.mp3'), ('bulletin','ev1')])

    def test_without_tok_resolves_same_known_file_before_bulletin(self):
        self.assertEqual(self.run_case(False), [('lookup','h00m00.mp3'), ('bulletin','ev1')])

    def test_missing_locution_after_tok_releases_bulletin(self):
        self.assertEqual(self.run_case(True, False), [('lookup',None), ('bulletin','ev1')])
