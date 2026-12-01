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

if __name__ == "__main__":
    unittest.main()
