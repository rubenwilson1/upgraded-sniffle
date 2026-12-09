import ast
import logging
import time
import unittest
from collections import deque
from types import SimpleNamespace
from unittest.mock import Mock


SRC = open("main_app.py", encoding="utf-8").read()


def extract(name):
    tree = ast.parse(SRC)
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            for item in node.body:
                if isinstance(item, ast.FunctionDef) and item.name == name:
                    return compile(ast.Module(body=[item], type_ignores=[]), "<x>", "exec")
    raise AssertionError(name)


NS = {
    "logging": logging,
    "time": time,
    "deque": deque,
}


def make_self(busy=False):
    deck1 = SimpleNamespace(deck_num=1, _play_token=10, is_playing=False)
    deck5 = SimpleNamespace(deck_num=5, _play_token=20, is_playing=busy)
    calls = []
    engine = SimpleNamespace(
        scheduler_paused=False,
        principal_decks=[deck1, deck5],
        player_sintonias=SimpleNamespace(deck_num=2, _play_token=30, is_playing=False),
        player_auxiliar=SimpleNamespace(deck_num=3, _play_token=40, is_playing=False),
        player_principal=deck1,
        master_bus=SimpleNamespace(remote_audio=SimpleNamespace(receivers=[])),
    )
    obj = SimpleNamespace(
        _pending_scheduled_events=deque([{"name": "ev1", "_wait_for_tracks": [(5, 20)]}]),
        _blocked_events=deque(),
        _dtmf_events=deque(),
        _automatic_time_playback=None,
        audio_engine=engine,
        _event_lock=False,
        _immediate_fade_active=False,
        _dtmf_active=False,
        relay_live=False,
        _stop_after_track=None,
        _deferred_hourly_announcement=None,
        _programme_deck=1,
        _programme_track_busy=lambda: busy,
        _automatic_time_is_playing=lambda: False,
        _execute_scheduled_event=lambda ev: calls.append(ev),
    )
    return obj, calls


class FinishDispatchesPendingEventTests(unittest.TestCase):
    """Un fin de pista (de CUALQUIER deck) da oportunidad a los eventos en cola
    con las condiciones del reintento del reloj: antes solo lo hacia el fin del
    deck principal actual y, si una salida silenciosa lo saltaba, el evento
    esperaba al reintento (que exige silencio total) hasta caducar."""

    def setUp(self):
        self.cls = {}
        exec(extract("_on_deck_track_finished"), dict(NS), self.cls)
        self.fn = self.cls["_on_deck_track_finished"]

    def test_fin_en_otro_deck_lanza_el_evento(self):
        obj, calls = make_self(busy=False)
        # El par (5,20) se retira y, aunque el fin viene del deck 5 mientras el
        # principal actual es el 1, el evento se lanza.
        self.fn(obj, 5, 20)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["name"], "ev1")
        self.assertEqual(len(obj._pending_scheduled_events), 0)

    def test_programa_ocupado_no_lanza(self):
        obj, calls = make_self(busy=True)
        self.fn(obj, 5, 20)
        self.assertEqual(calls, [])
        self.assertEqual(len(obj._pending_scheduled_events), 1)

    def test_espera_pendiente_no_lanza(self):
        obj, calls = make_self(busy=False)
        self.fn(obj, 1, 99)  # fin de otra pista: la espera sigue
        self.assertEqual(calls, [])
        self.assertEqual(obj._pending_scheduled_events[0]["_wait_for_tracks"], [(5, 20)])


if __name__ == "__main__":
    unittest.main()
