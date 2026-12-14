"""Characterize playlist refresh and restart during a hidden event, off air."""
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
import tempfile
import unittest

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

import main_app as m
from player import DeckListWidget


class PlaylistPreservationDuringEvent(unittest.TestCase):
    def setUp(self):
        self.qt = QApplication.instance() or QApplication([])
        scope = ExitStack(); self.addCleanup(scope.close)
        self.tmp = scope.enter_context(tempfile.TemporaryDirectory())
        scope.enter_context(patch.object(m, 'DATA_DIR', self.tmp))
        scope.enter_context(patch.object(m.accessibility, 'speak_player', Mock()))
        self.owner = self.make_owner()
        self.paths = ['first.wav', 'same.wav', 'distinct.wav', 'same.wav']
        self.owner._playlist_replace(self.paths, 'test.m3u', self.owner.deck_principal_list, announce=False)
        self.owner.list_tracks.setCurrentRow(3)
        self.owner.deck_principal_list.setCurrentRow(3)

    def make_owner(self):
        player = SimpleNamespace(is_playing=True, _play_token=24)
        secondary = SimpleNamespace(is_playing=True)
        obj = SimpleNamespace(
            list_tracks=m.RadioPlaylistWidget(), deck_principal_list=DeckListWidget('Principal'),
            deck_sintonias_list=DeckListWidget('Sintonías'), deck_auxiliar_list=DeckListWidget('Auxiliar'),
            audio_engine=SimpleNamespace(player_principal=player, player_sintonias=secondary,
                                         player_auxiliar=secondary),
            _hidden_event_playback=(player, player._play_token), _priority_queue=[],
            _secondary_track_label=str, EVENT_ENTRY_ROLE=m.RadioAutomationMainWindow.EVENT_ENTRY_ROLE,
            _last_playlist_session=None, _session_write_busy=False,
        )
        for name in ('_refresh_playlist_schedule', '_hidden_event_active', '_playlist_session_state',
                     '_write_playlist_session', '_save_playlist_session', '_restore_playlist_session',
                     '_playlist_replace', '_playlist_entries', '_get_playlist_items',
                     '_replace_principal_for_event_m3u'):
            setattr(obj, name, getattr(m.RadioAutomationMainWindow, name).__get__(obj))
        for widget in (obj.list_tracks, obj.deck_principal_list, obj.deck_sintonias_list, obj.deck_auxiliar_list):
            self.addCleanup(widget.close)
        return obj

    def view(self, obj):
        w = obj.deck_principal_list
        return ([ (w.item(i).data(Qt.UserRole), w.item(i).text(), w.item(i).checkState())
                   for i in range(w.count())], w.currentRow(), obj.list_tracks.currentRow())

    def test_refresh_leaves_order_duplicate_cursor_marks_and_rows_untouched(self):
        obj = self.owner
        selected = obj.deck_principal_list.currentItem()
        selected.setData(Qt.UserRole + 1, True)
        selected.setCheckState(Qt.Checked)
        before = self.view(obj)
        refresh = Mock(wraps=obj.deck_principal_list.set_tracks)
        obj.deck_principal_list.set_tracks = refresh
        obj._refresh_playlist_schedule()
        refresh.assert_not_called()
        self.assertEqual(self.view(obj), before)
        self.assertIs(obj.deck_principal_list.currentItem(), selected)

    def test_session_round_trip_restores_order_source_and_duplicate_cursor(self):
        source = self.owner
        session = source._playlist_session_state()
        self.assertTrue(source._save_playlist_session(sync=True))
        self.assertTrue((Path(self.tmp) / 'playlist_session.json').is_file())
        restarted = self.make_owner()
        restarted._restore_playlist_session()
        self.assertEqual(restarted._get_playlist_items(), self.paths)
        self.assertEqual(restarted._playlist_file, 'test.m3u')
        self.assertEqual(restarted.list_tracks.currentRow(), 3)
        self.assertEqual(restarted.deck_principal_list.currentRow(), 3)
        self.assertEqual(restarted._playlist_session_state(), session)

    def test_session_does_not_replay_a_temporary_event_or_priority_request(self):
        obj = self.owner
        row = obj.list_tracks.add_track_path('ephemeral-event.wav', insert_row=1)
        row.setData(obj.EVENT_ENTRY_ROLE, True)
        obj._refresh_playlist_schedule()
        obj.deck_principal_list.setCurrentRow(4)
        obj._priority_queue = [(1, 'same.wav')]
        self.assertTrue(obj._save_playlist_session(sync=True))
        restarted = self.make_owner()
        restarted._restore_playlist_session()
        self.assertEqual(restarted._get_playlist_items(), self.paths)
        self.assertEqual(restarted.deck_principal_list.currentRow(), 3)
        self.assertEqual(restarted._priority_queue, [])

    def test_current_opt_in_m3u_replacement_is_saved_as_principal(self):
        obj = self.owner
        event_paths = ['event-one.wav', 'event-two.wav']
        obj._replace_principal_for_event_m3u(event_paths, 'event.m3u', 0)
        self.assertTrue(obj._hidden_event_active())
        self.assertNotEqual(obj._get_playlist_items(), self.paths)
        self.assertTrue(obj._save_playlist_session(sync=True))
        restarted = self.make_owner()
        restarted._restore_playlist_session()
        self.assertEqual(restarted._get_playlist_items(), event_paths)
        self.assertEqual(restarted._playlist_file, 'event.m3u')

    def test_current_config_snapshot_includes_event_rows_that_session_excludes(self):
        obj = self.owner
        row = obj.list_tracks.add_track_path('ephemeral-event.wav', insert_row=1)
        row.setData(obj.EVENT_ENTRY_ROLE, True)
        self.assertIn('ephemeral-event.wav', obj._get_playlist_items())
        self.assertNotIn('ephemeral-event.wav', obj._playlist_session_state()['decks'][0]['entries'])
