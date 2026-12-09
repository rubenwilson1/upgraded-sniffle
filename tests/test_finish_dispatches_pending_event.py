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
        _silence_timer=SimpleNamespace(isActive=lambda: False),
        _hidden_event_playback=None,
        _event_m3u_remaining=deque(),
        audio_engine=engine,
        _event_lock=False,
        _immediate_fade_active=False,
        _dtmf_active=False,
        relay_live=False,
        _stop_after_track=None,
        _deferred_hourly_announcement=None,
        _programme_deck=1,
        _finish_event_recording=lambda _owner: None,
        _check_event_lock=lambda: False,
        _next_track_deck=lambda *a, **k: calls.append({"name": "_next_track_deck", "args": (a, k)}),
        _programme_track_busy=lambda: busy,
        _automatic_time_is_playing=lambda: False,
        _execute_scheduled_event=lambda ev: calls.append(ev),
    )
    obj._pending_event_dispatch_blocker = lambda: make_self.blocker_fn(obj)
    return obj, calls


class FinishDispatchesPendingEventTests(unittest.TestCase):
    """Un fin de pista (de CUALQUIER deck) da oportunidad a los eventos en cola
    con las condiciones del reintento del reloj: antes solo lo hacia el fin del
    deck principal actual y, si una salida silenciosa lo saltaba, el evento
    esperaba al reintento (que exige silencio total) hasta caducar."""

    def setUp(self):
        self.cls = {}
        exec(extract("_on_deck_track_finished"), dict(NS), self.cls)
        exec(extract("_pending_event_dispatch_blocker"), dict(NS), self.cls)
        self.fn = self.cls["_on_deck_track_finished"]
        make_self.blocker_fn = self.cls["_pending_event_dispatch_blocker"]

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


    def test_locucion_horaria_no_bloquea_el_evento(self):
        # La locución horaria sonando en el otro deck NO retiene el evento:
        # al terminar la pista esperada, el evento se lanza (pedido de Rubén).
        obj, calls = make_self(busy=False)
        deck5 = obj.audio_engine.principal_decks[1]
        deck5.is_playing = True
        obj._automatic_time_playback = (deck5, 20)
        obj._pending_scheduled_events[0]["_wait_for_tracks"] = [(1, 10)]
        self.fn(obj, 1, 10)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["name"], "ev1")
        self.assertEqual(len(obj._pending_scheduled_events), 0)

    def test_otra_pista_sonando_si_bloquea(self):
        # Una pista normal (no la locución) en otro deck sí retiene el evento.
        obj, calls = make_self(busy=False)
        deck5 = obj.audio_engine.principal_decks[1]
        deck5.is_playing = True
        obj._pending_scheduled_events[0]["_wait_for_tracks"] = []
        self.assertEqual(obj._pending_event_dispatch_blocker(), "programa ocupado")

    def test_blocker_sin_eventos_y_esperando(self):
        obj, calls = make_self(busy=False)
        obj._pending_scheduled_events.clear()
        self.assertEqual(obj._pending_event_dispatch_blocker(), "sin eventos")
        obj, calls = make_self(busy=False)
        self.assertEqual(obj._pending_event_dispatch_blocker(), "esperando el fin de otra pista")

    def test_fin_en_deck_retirado_con_aire_libre_avanza(self):
        # El fin llega de un deck que ya no es el principal y no suena nada:
        # no se ignora; el programa avanza en lugar de dejar el aire muerto.
        obj, calls = make_self(busy=False)
        obj._pending_scheduled_events.clear()
        obj.audio_engine.player_principal = obj.audio_engine.principal_decks[1]  # deck 5
        self.fn(obj, 1, 10)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["name"], "_next_track_deck")

    def test_fin_en_deck_retirado_con_principal_sonando_se_ignora(self):
        # El deck principal sigue sonando: el fin del deck retirado se ignora.
        obj, calls = make_self(busy=False)
        obj._pending_scheduled_events.clear()
        deck5 = obj.audio_engine.principal_decks[1]
        deck5.is_playing = True
        obj.audio_engine.player_principal = deck5
        self.fn(obj, 1, 10)
        self.assertEqual(calls, [])

if __name__ == "__main__":
    unittest.main()
