"""Test the actual event checkbox binding with Qt, no on-air profile."""
import ast
import logging
import os
from collections import deque
import tempfile
import time
from types import SimpleNamespace
from pathlib import Path
import sys
import unittest

if sys.platform != "win32":
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6 import QtCore, QtTest, QtWidgets

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import native_scheduler

SOURCE = Path(__file__).resolve().parents[1] / "main_app.py"


def extract(*names, env=None):
    tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
    nodes = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names]
    env = {} if env is None else env
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(SOURCE), "exec"), env)
    return env


class EventM3UPrincipalTests(unittest.TestCase):
    def setUp(self):
        self.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        self.binding = extract("_bind_event_m3u_principal", "_supports_event_m3u_principal",
                               env={"QCheckBox": QtWidgets.QCheckBox})["_bind_event_m3u_principal"]
        self.window = QtWidgets.QWidget()
        self.addCleanup(self.window.close)
        self.form = QtWidgets.QFormLayout(self.window)
        self.action = QtWidgets.QComboBox()
        self.action.addItems(["Reproducir Archivo de Audio...", "Reproducir podcast (RSS)"])
        self.path = QtWidgets.QLineEdit()
        self.kind = QtWidgets.QComboBox()
        self.kind.addItems(["Normal", "Superpuesto"])
        for widget in (self.action, self.path, self.kind):
            self.form.addRow(widget)
        self.window.show()

    def test_off_by_default_and_visible_only_for_normal_m3u(self):
        box = self.binding(self.form, self.action, self.path, self.kind, None)
        self.assertTrue(box.isHidden())
        self.path.setText('"C:/Fixture con espacios/LISTA.M3U"')
        self.assertFalse(box.isHidden())
        self.assertFalse(box.isChecked())
        self.assertTrue(box.accessibleDescription())
        QtTest.QTest.keyClick(box, QtCore.Qt.Key_Space)
        self.assertTrue(box.isChecked())
        self.kind.setCurrentText("Superpuesto")
        self.assertTrue(box.isHidden())
        self.kind.setCurrentText("Normal")
        self.action.setCurrentText("Reproducir podcast (RSS)")
        self.assertTrue(box.isHidden())
        self.action.setCurrentText("Reproducir Archivo de Audio...")
        self.path.setText("test.mp3")
        self.assertTrue(box.isHidden())

    def test_saved_selection_reopens_checked(self):
        self.path.setText("fixture.m3u")
        box = self.binding(self.form, self.action, self.path, self.kind, True)
        self.assertFalse(box.isHidden())
        self.assertTrue(box.isChecked())


def extract_methods(env, *names):
    tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
    for cls in tree.body:
        if isinstance(cls, ast.ClassDef) and cls.name == "RadioAutomationMainWindow":
            nodes = [n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name in names]
            exec(compile(ast.Module(body=nodes, type_ignores=[]), str(SOURCE), "exec"), env)
            return


class EventM3UDispatchTests(unittest.TestCase):
    def setUp(self):
        self.files = tempfile.TemporaryDirectory()
        self.addCleanup(self.files.cleanup)
        self.a = str(Path(self.files.name, "one.mp3"))
        self.b = str(Path(self.files.name, "two.mp3"))
        Path(self.a).touch()
        Path(self.b).touch()
        self.missing = str(Path(self.files.name, "missing.mp3"))
        self.entries = [self.missing, self.a, self.b]
        self.calls = []
        dummy = lambda *args, **kwargs: None
        deck = SimpleNamespace(is_playing=True, _play_token=1, deck_num=1, volume_pct=80)
        deck.play_track = lambda path, *args, **kw: self.calls.append(("play", path))
        deck.stop = lambda: self.calls.append(("stop", "principal"))
        def stopped(name):
            return SimpleNamespace(is_playing=False, source_id=name,
                                   stop=lambda: self.calls.append(("stop", name)))
        engine = SimpleNamespace(player_principal=deck, player_sintonias=stopped("sintonias"),
                                 player_intro=stopped("intro"), player_toks=stopped("tok"),
                                 player_hora=stopped("hora"), principal_decks=[deck],
                                 fade_settings={"enabled": False}, scheduler_paused=False,
                                 master_bus=SimpleNamespace(clear_source=dummy), stop_principal=deck.stop)
        self.list = ["old.mp3"]
        target = object()
        self.obj = SimpleNamespace(audio_engine=engine, _event_lock=None,
            _pending_scheduled_events=deque(), _overlay_decks=[], _crossfading=False,
            _silence_timer=SimpleNamespace(stop=dummy), _intro_timer=SimpleNamespace(stop=dummy),
            _dtmf_active=False, _programme_track_busy=lambda: deck.is_playing,
            _automatic_time_is_playing=lambda: False, _automatic_remote_busy=lambda: False,
            _event_wait_expired=lambda *args: False, _high_priority_pending=lambda: False,
            relay_live=False, relay=SimpleNamespace(thread=None),
            _queue_pending_events=lambda events, **kwargs: self.obj._pending_scheduled_events.extend(events),
            _expand_m3u_files=lambda paths: list(self.entries),
            _resolve_playable_path=lambda path, *args: (path, False, None),
            _event_track_fades=lambda path: {}, _send_event_metadata=dummy,
            _mark_hidden_event=dummy, _protect_event=dummy, _event_m3u_started_marks=dummy,
            _cancel_remote_event_playback=dummy, _check_event_recording=dummy,
            _finish_event_recording=dummy, _start_event_recording=dummy,
            _resume_programme_if_idle=dummy, _set_deck_status=dummy,
            _stop_overlay_decks_for_immediate=lambda: self.calls.append(("stop", "overlay")),
            _hidden_event_active=lambda: False, _prune_priority_queue=dummy,
            deck_principal_list=target, _programme_deck=1, _playlist_file=None,
            list_tracks=SimpleNamespace(setCurrentRow=lambda row: self.calls.append(("cursor", row)),
                count=lambda: len(self.list), item=lambda row: self.list[row], get_item_path=lambda item: item),
            _playlist_replace=lambda entries, source, dest, announce: (self.list.__setitem__(slice(None), list(entries)),
                setattr(self.obj, "_playlist_file", source), self.calls.append(("replace", source, dest, announce))),
            intro_music_started=SimpleNamespace(emit=dummy))
        self.deck = deck
        def mark_hidden():
            active = self.obj.audio_engine.player_principal
            self.obj._hidden_event_playback = (active,active._play_token)
        self.obj._mark_hidden_event = mark_hidden
        env = extract("_supports_event_m3u_principal", "_event_m3u_waits_for_end", env=dict(
            logging=logging, time=time, os=os, deque=deque, _REMOTE_RECEPTION_ACTIONS=(),
            virtual_spec=lambda path: None, play_instead_of_insert=lambda ev: ev,
            event_start_marks=lambda *a: {"called": dummy, "opened": dummy, "started": dummy},
            audio_config=SimpleNamespace(principal_volume=100, emision_use_dsp=False),
            native_scheduler=native_scheduler,
            accessibility=SimpleNamespace(speak_player=dummy)))
        methods = ("_execute_event_action", "_execute_scheduled_event", "_execute_immediate_event",
                   "_transition_ready", "_replace_principal_for_event_m3u", "_protected_hourly_in_progress",
                   "_track_principal_event_m3u_row", "_continue_event_m3u")
        extract_methods(env, *methods)
        for name in methods:
            setattr(self.obj, name, env[name].__get__(self.obj))
        self.ev = {"name": "fixture", "action": "Reproducir Archivo de Audio...",
                   "kind": "Normal", "param": "fixture.m3u", "m3u_principal": True}

    def test_normal_waits_even_on_overlap_then_updates_visible_cursor(self):
        self.obj._execute_scheduled_event(dict(self.ev, _crossfade_dispatch=True))
        self.assertEqual(self.calls, [])
        self.assertEqual(self.list, ["old.mp3"])
        self.obj._transition_ready(1)
        self.assertEqual(self.calls, [])
        self.deck.is_playing = False
        ev = self.obj._pending_scheduled_events.popleft()
        self.obj._execute_scheduled_event(dict(ev, _queue_dispatch=True))
        self.assertEqual(self.list, self.entries)
        self.assertIn(("cursor", 1), self.calls)
        self.assertEqual(self.calls[-1], ("play", self.a))
        self.assertTrue(self.obj._continue_event_m3u())
        self.assertEqual(self.calls[-2:], [("cursor", 2), ("play", self.b)])

    def test_loaded_principal_defers_first_song_until_presenter_returns(self):
        self.obj._pause_return_due = object()
        self.obj._presenter_m3u_pause_due = lambda path: path == self.a
        hold = []
        self.obj._hold_m3u_for_pause_return = lambda callback: (hold.append(callback) or True)
        self.deck.is_playing = False
        self.obj._execute_scheduled_event(self.ev)
        self.assertEqual(len(hold), 1)
        self.assertNotIn(("play", self.a), self.calls)
        self.assertEqual(self.list, ["old.mp3"])
        self.obj._pause_return_due = None
        hold[0]()
        self.assertEqual(self.list, self.entries)
        self.assertEqual(self.calls[-1], ("play", self.a))

    def test_loaded_principal_keeps_indicativo_then_holds_music_without_advancing_cursor(self):
        self.obj._pause_return_due = object()
        self.obj._presenter_m3u_pause_due = lambda path: path == self.b
        hold = []
        self.obj._hold_m3u_for_pause_return = lambda callback: (hold.append(callback) or True)
        self.deck.is_playing = False
        self.obj._execute_scheduled_event(self.ev)
        self.assertEqual(self.calls[-1], ("play", self.a))
        self.assertTrue(self.obj._continue_event_m3u(crossfade=True))
        self.assertEqual(self.calls[-1], ("play", self.a))
        self.assertFalse(hold)
        self.assertTrue(self.obj._continue_event_m3u())
        self.assertEqual(len(hold), 1)
        self.assertEqual(self.calls[-1], ("play", self.a))
        self.obj._pause_return_due = None
        hold[0]()
        self.assertEqual(self.calls[-2:], [("cursor", 2), ("play", self.b)])

    def test_immediate_starts_without_waiting_and_preserves_first_entry_order(self):
        self.obj._execute_scheduled_event(dict(self.ev, immediate=True))
        self.assertEqual(self.list, self.entries)
        self.assertIn(("cursor", 1), self.calls)
        self.assertIn(("stop", "tok"), self.calls)
        self.assertIn(("stop", "overlay"), self.calls)
        self.assertEqual(self.calls[-1], ("play", self.a))
        self.assertFalse(self.obj._pending_scheduled_events)

    def test_legacy_event_plays_invisibly_and_does_not_replace(self):
        self.ev.pop("m3u_principal")
        self.deck.is_playing = False
        self.obj._execute_scheduled_event(self.ev)
        self.assertEqual(self.list, ["old.mp3"])
        self.assertEqual(self.calls[-1], ("play", self.a))
        self.assertTrue(self.obj._continue_event_m3u())
        self.assertEqual(self.calls[-1], ("play", self.b))

    def test_missing_media_never_moves_the_previous_list(self):
        self.entries[:] = [self.missing]
        self.deck.is_playing = False
        self.obj._execute_scheduled_event(self.ev)
        self.assertEqual(self.list, ["old.mp3"])
        self.assertEqual(self.calls, [])
