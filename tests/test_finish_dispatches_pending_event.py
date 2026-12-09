import ast
import logging
import time
import unittest
from collections import deque
from types import SimpleNamespace


SRC = open("main_app.py", encoding="utf-8").read()


def extract(name):
    tree = ast.parse(SRC)
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            for item in node.body:
                if isinstance(item, ast.FunctionDef) and item.name == name:
                    return compile(ast.Module(body=[item], type_ignores=[]), "<x>", "exec")
    raise AssertionError(name)


ACCESSIBILITY = SimpleNamespace(speak_player=lambda *a, **k: None)

NS = {
    "logging": logging,
    "time": time,
    "deque": deque,
    "accessibility": ACCESSIBILITY,
    "play_instead_of_insert": lambda ev: ev,
}


def make_self(deck5_playing=False):
    deck1 = SimpleNamespace(deck_num=1, _play_token=10, is_playing=False)
    deck5 = SimpleNamespace(deck_num=5, _play_token=20, is_playing=deck5_playing)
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
        _pending_scheduled_events=deque([{"name": "ev1", "_wait_for_tracks": [(1, 10)]}]),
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
        _programme_track_busy=lambda: deck5_playing,
        _execute_scheduled_event=lambda ev: calls.append(ev),
    )
    obj._pending_event_dispatch_blocker = lambda: make_self.blocker_fn(obj)
    obj._hidden_event_active = lambda: make_self.hidden_fn(obj)
    return obj, calls


class FinishDispatchesPendingEventTests(unittest.TestCase):
    """Al terminar la pista esperada, el evento en cola se lanza aunque la
    lista haya pasado a otra pista (fundido) o suene la locución horaria
    (fallo del informativo de las 23:00 y de las 00:00, dic 2026)."""

    def setUp(self):
        self.cls = {}
        for name in ("_on_deck_track_finished", "_pending_event_dispatch_blocker", "_hidden_event_active"):
            exec(extract(name), dict(NS), self.cls)
        self.fn = self.cls["_on_deck_track_finished"]
        make_self.blocker_fn = self.cls["_pending_event_dispatch_blocker"]
        make_self.hidden_fn = self.cls["_hidden_event_active"]

    def test_fin_en_otro_deck_lanza_el_evento(self):
        obj, calls = make_self()
        self.fn(obj, 1, 10)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["name"], "ev1")
        self.assertTrue(calls[0]["_queue_dispatch"])
        self.assertEqual(len(obj._pending_scheduled_events), 0)

    def test_cancion_en_otro_deck_no_retiene_el_evento(self):
        # La secuencia exacta del 10 dic 00:00: la lista pasó al deck 5
        # (fundido) mientras el evento esperaba el fin del deck 1: al terminar
        # el deck 1 el evento se lanza igualmente (la música nueva cede).
        obj, calls = make_self(deck5_playing=True)
        self.fn(obj, 1, 10)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["name"], "ev1")
        self.assertTrue(calls[0]["_queue_dispatch"])
        self.assertEqual(len(obj._pending_scheduled_events), 0)

    def test_espera_pendiente_no_lanza(self):
        obj, calls = make_self()
        obj.audio_engine.principal_decks[0].is_playing = True  # deck 1 suena token 10
        self.fn(obj, 1, 99)  # fin de otra pista: la espera sigue
        self.assertEqual(calls, [])
        self.assertEqual(obj._pending_scheduled_events[0]["_wait_for_tracks"], [(1, 10)])

    def test_locucion_horaria_no_bloquea_el_evento(self):
        # La locución horaria automática sonando en el otro deck (marcada como
        # evento oculto y como locución) NO retiene el evento.
        obj, calls = make_self()
        deck5 = obj.audio_engine.principal_decks[1]
        deck5.is_playing = True
        obj._automatic_time_playback = (deck5, 20)
        obj._hidden_event_playback = (deck5, 20)
        self.fn(obj, 1, 10)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["name"], "ev1")
        self.assertEqual(len(obj._pending_scheduled_events), 0)

    def test_otro_evento_sonando_si_retiene(self):
        # Eventos consecutivos (informativo y luego recepción remota): mientras
        # suena el primer evento, el segundo espera.
        obj, calls = make_self()
        deck5 = obj.audio_engine.principal_decks[1]
        deck5.is_playing = True
        obj._hidden_event_playback = (deck5, 20)  # otro evento, no la locución
        obj.audio_engine.player_principal = deck5  # el evento suena en el principal
        self.assertEqual(obj._pending_event_dispatch_blocker(), "otro evento sonando")
        self.fn(obj, 1, 10)
        self.assertEqual(calls, [])
        self.assertEqual(len(obj._pending_scheduled_events), 1)

    def test_espera_de_pista_que_ya_no_suena_se_descarta(self):
        # La pista esperada ya no existe (parada sin aviso, cambio de token):
        # la espera obsoleta se limpia y el evento se lanza en vez de caducar.
        obj, calls = make_self()
        obj.audio_engine.principal_decks[0].is_playing = False  # deck 1 parado
        self.assertIsNone(obj._pending_event_dispatch_blocker())
        self.assertEqual(obj._pending_scheduled_events[0]["_wait_for_tracks"], [])

    def test_espera_viva_no_se_descarta(self):
        obj, calls = make_self()
        obj.audio_engine.principal_decks[0].is_playing = True  # deck 1 suena token 10
        self.assertEqual(obj._pending_event_dispatch_blocker(), "esperando el fin de otra pista")
        self.assertEqual(obj._pending_scheduled_events[0]["_wait_for_tracks"], [(1, 10)])

    def test_blocker_sin_eventos(self):
        obj, calls = make_self()
        obj._pending_scheduled_events.clear()
        self.assertEqual(obj._pending_event_dispatch_blocker(), "sin eventos")

    def test_fin_en_deck_retirado_con_aire_libre_avanza(self):
        # El fin llega de un deck que ya no es el principal y no suena nada:
        # no se ignora; el programa avanza en lugar de dejar el aire muerto.
        obj, calls = make_self()
        obj._pending_scheduled_events.clear()
        obj.audio_engine.player_principal = obj.audio_engine.principal_decks[1]  # deck 5
        self.fn(obj, 1, 10)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["name"], "_next_track_deck")

    def test_fin_en_deck_retirado_con_principal_sonando_se_ignora(self):
        # El deck principal sigue sonando: el fin del deck retirado se ignora.
        obj, calls = make_self()
        obj._pending_scheduled_events.clear()
        deck5 = obj.audio_engine.principal_decks[1]
        deck5.is_playing = True
        obj.audio_engine.player_principal = deck5
        self.fn(obj, 1, 10)
        self.assertEqual(calls, [])


def make_exec_self(programme_busy):
    """Mocks para _execute_scheduled_event en el tramo de recolocado."""
    calls = []
    engine = SimpleNamespace(
        scheduler_paused=False,
        principal_decks=[],
        player_principal=SimpleNamespace(is_playing=False),
        master_bus=SimpleNamespace(remote_audio=SimpleNamespace(receivers=[])),
    )
    obj = SimpleNamespace(
        _pending_scheduled_events=deque(),
        _blocked_events=deque(),
        _overlay_decks=[],
        _event_lock=False,
        _dtmf_active=False,
        relay_live=False,
        audio_engine=engine,
        _event_wait_expired=lambda ev: False,
        _programme_track_busy=lambda: programme_busy,
        _automatic_remote_busy=lambda: False,
        _queue_pending_events=lambda evs, front=False: calls.append(("requeue", list(evs), front)),
        _execute_immediate_event=lambda ev: calls.append(("immediate", ev)),
        _download_podcast_event=lambda ev: calls.append(("podcast", ev)),
        _cancel_remote_event_playback=lambda: None,
        _check_event_recording=lambda: None,
        _finish_event_recording=lambda k: None,
        _start_event_recording=lambda ev: None,
        _execute_event_action=lambda ev: calls.append(("executed", ev)),
        _hidden_event_active=lambda: False,
        _dtmf_next=lambda: None,
    )
    return obj, calls


class QueueDispatchSkipsRequeueTests(unittest.TestCase):
    """Un evento lanzado desde la cola ya pasó el filtro del planificador: la
    recolocación por 'programa ocupado' no puede devolverlo a la espera (eso
    dejaba el informativo esperando a que acabara la siguiente canción)."""

    def setUp(self):
        self.cls = {}
        exec(extract("_execute_scheduled_event"), dict(NS), self.cls)
        self.fn = self.cls["_execute_scheduled_event"]

    def test_evento_de_cola_no_se_recoloca_por_musica(self):
        obj, calls = make_exec_self(programme_busy=True)
        self.fn(obj, {"name": "boletín informativo", "action": "Reproducir Archivo de Audio...",
                      "param": "x.mp3", "_queue_dispatch": True})
        kinds = [c[0] for c in calls]
        self.assertIn("executed", kinds)
        self.assertNotIn("requeue", kinds)

    def test_evento_normal_si_se_recoloca_por_musica(self):
        # Fuera de la cola (p. ej. ejecución directa), la protección sigue.
        obj, calls = make_exec_self(programme_busy=True)
        self.fn(obj, {"name": "boletín informativo", "action": "Reproducir Archivo de Audio...",
                      "param": "x.mp3"})
        kinds = [c[0] for c in calls]
        self.assertIn("requeue", kinds)
        self.assertNotIn("executed", kinds)

    def test_evento_de_cola_respeta_espera_y_remoto(self):
        # El distintivo solo salta la ocupación por música: espera de pistas y
        # recepción remota automática siguen recolocando.
        obj, calls = make_exec_self(programme_busy=False)
        self.fn(obj, {"name": "ev", "action": "Reproducir Archivo de Audio...",
                      "param": "x.mp3", "_queue_dispatch": True, "_wait_for_tracks": [(1, 10)]})
        kinds = [c[0] for c in calls]
        self.assertIn("requeue", kinds)
        self.assertNotIn("executed", kinds)


if __name__ == "__main__":
    unittest.main()
