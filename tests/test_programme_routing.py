"""Regression tests for programme playlist routing, without audio or Qt."""
import ast
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

tree = ast.parse((Path(__file__).resolve().parents[1] / "main_app.py").read_text(encoding="utf-8-sig"))
def method(name):
    node = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == name)
    ns = {}
    exec(compile(ast.Module(body=[node], type_ignores=[]), "<programme>", "exec"), ns)
    return ns[name]

class ProgrammeTests(unittest.TestCase):
    def principal(self, row, queue=()):
        tracks = Mock()
        tracks.count.return_value = 3
        tracks.currentRow.return_value = row
        return SimpleNamespace(
            _programme_deck=1, _playing_row=row, list_tracks=tracks,
            _priority_queue=list(queue), relay_live=False, _event_lock=False,
            _dtmf_active=False, _pending_scheduled_events=[],
            _hidden_event_active=lambda: False, _automatic_time_is_playing=lambda: False,
            audio_engine=SimpleNamespace(master_bus=SimpleNamespace(remote_audio=SimpleNamespace(receivers=[]))),
            _play_deck=Mock(), _play_sintonias=Mock(return_value=True))
    def test_principal_wrap(self):
        obj = self.principal(2)
        method("_next_track_deck")(obj, 1, auto_advance=True)
        obj.list_tracks.setCurrentRow.assert_called_once_with(0)
        obj._play_deck.assert_called_once_with(1, auto_advance=True)
        obj._play_sintonias.assert_not_called()
    def test_principal_middle(self):
        obj = self.principal(0)
        method("_next_track_deck")(obj, 1, auto_advance=True)
        obj.list_tracks.setCurrentRow.assert_called_once_with(1)
        obj._play_sintonias.assert_not_called()
    def test_explicit_queue_switch(self):
        obj = self.principal(2, [(2, "jingle.mp3")])
        method("_next_track_deck")(obj, 1, auto_advance=True)
        obj._play_sintonias.assert_called_once_with(queued_path="jingle.mp3")
        obj._play_deck.assert_not_called()
    def test_stale_principal_advance(self):
        obj = self.principal(2)
        obj._programme_deck = 2
        method("_next_track_deck")(obj, 1, auto_advance=True)
        obj._play_deck.assert_not_called()
        obj._play_sintonias.assert_not_called()
    def test_invalid_queue_origin(self):
        obj = self.principal(2, [(3, "aux.mp3")])
        method("_next_track_deck")(obj, 1, auto_advance=True)
        obj.list_tracks.setCurrentRow.assert_called_once_with(0)
        obj._play_sintonias.assert_not_called()

    def test_sintonias_unauthorized(self):
        obj = SimpleNamespace(_programme_deck=1)
        fn = method("_play_sintonias")
        fn.__globals__["logging"] = Mock()
        self.assertFalse(fn(obj))
        self.assertEqual(obj._programme_deck, 1)

    def test_sintonias_stale_advance(self):
        obj = SimpleNamespace(_programme_deck=1)
        self.assertFalse(method("_advance_secondary_playlist")(obj, 2))

    def test_sintonias_wrap(self):
        widget = Mock()
        widget.count.return_value = 3
        widget.item.return_value.data.return_value = "jingle.mp3"
        obj = SimpleNamespace(_programme_deck=2, _secondary_playing_rows={2: 2},
                              _priority_queue=[], deck_sintonias_list=widget,
                              deck_auxiliar_list=Mock(), _play_sintonias=Mock(return_value=True))
        fn = method("_advance_secondary_playlist")
        fn.__globals__.update(os=SimpleNamespace(path=SimpleNamespace(isfile=lambda p: True)),
                              Qt=SimpleNamespace(UserRole=32))
        self.assertTrue(fn(obj, 2))
        widget.setCurrentRow.assert_called_once_with(0)
        obj._play_sintonias.assert_called_once_with(auto_advance=True)

    def test_retired_principal_completion(self):
        deck = SimpleNamespace(deck_num=1, _play_token=7, is_playing=False)
        obj = SimpleNamespace(_programme_deck=2, _hidden_event_playback=None,
            _automatic_time_playback=None, audio_engine=SimpleNamespace(
                principal_decks=[deck], player_principal=deck,
                player_sintonias=SimpleNamespace(deck_num=2),
                player_auxiliar=SimpleNamespace(deck_num=3),
                master_bus=SimpleNamespace(remote_audio=SimpleNamespace(receivers=[]))),
            _advance_secondary_playlist=Mock(), _next_track_deck=Mock())
        method("_on_deck_track_finished")(obj, 1, 7)
        obj._advance_secondary_playlist.assert_not_called()
        obj._next_track_deck.assert_not_called()

    def test_stale_transition_token(self):
        deck = SimpleNamespace(deck_num=1, _play_token=8)
        obj = SimpleNamespace(audio_engine=SimpleNamespace(principal_decks=[deck],
            player_sintonias=SimpleNamespace(deck_num=2),
            player_auxiliar=SimpleNamespace(deck_num=3)), _next_track_deck=Mock())
        method("_transition_ready")(obj, 1, 7)
        obj._next_track_deck.assert_not_called()

if __name__ == "__main__":
    unittest.main()
