import ast
import datetime
import logging
import math
import time
import unittest
from functools import partial

import native_scheduler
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

def extract_module(name):
    tree = ast.parse(SRC)
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return compile(ast.Module(body=[node], type_ignores=[]), "<x>", "exec")
    raise AssertionError(name)


NS = {
    "logging": logging,
    "time": time,
    "deque": deque,
    "accessibility": ACCESSIBILITY,
    "play_instead_of_insert": lambda ev: ev,
    "native_scheduler": native_scheduler,
}

_env = {}
exec(extract_module("fade_envelope_shape"), {"math": math}, _env)
NS["fade_envelope_shape"] = _env["fade_envelope_shape"]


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
        for name in ("_on_deck_track_finished", "_pending_event_dispatch_blocker", "_hidden_event_active", "_finish_deferred_hourly_announcement"):
            exec(extract(name), dict(NS), self.cls)
        self.fn = self.cls["_on_deck_track_finished"]
        make_self.blocker_fn = self.cls["_pending_event_dispatch_blocker"]
        make_self.hidden_fn = self.cls["_hidden_event_active"]

    def _tok_handoff(self, *, found, deferred=True, immediate=False):
        obj, calls = make_self()
        deck = obj.audio_engine.principal_decks[1]
        obj.audio_engine.player_principal = deck
        obj._automatic_time_playback = (deck, 20)
        obj._pending_scheduled_events[0].update(name="informativo", immediate=immediate,
                                                _wait_for_tracks=[(5, 20)])
        stamp = datetime.datetime(2026, 12, 13, 0, 0)
        if deferred:
            obj._deferred_hourly_announcement = (deck, 20)
            obj._deferred_hourly_time = stamp
        obj._finish_deferred_hourly_announcement = lambda: self.cls["_finish_deferred_hourly_announcement"](obj)

        def lookup(scheduled):
            calls.append({"name": "buscar locución", "scheduled": scheduled})
            if found:
                deck._play_token += 1
                deck.is_playing = True
                obj._automatic_time_playback = (deck, deck._play_token)
            return found

        obj._start_automatic_hourly_announcement = lookup
        return obj, deck, calls, stamp

    def test_locucion_diferida_suena_antes_del_informativo_y_de_la_lista(self):
        obj, deck, calls, stamp = self._tok_handoff(found=True)
        self.fn(obj, 5, 20)
        self.assertEqual(calls, [{"name": "buscar locución", "scheduled": stamp}])
        self.assertEqual(obj._pending_event_dispatch_blocker(), "locución horaria o toks sonando")
        deck.is_playing = False
        self.fn(obj, 5, 21)
        self.assertEqual([ev["name"] for ev in calls], ["buscar locución", "informativo"])

    def test_locucion_diferida_no_encontrada_lanza_informativo_en_el_mismo_callback(self):
        obj, _, calls, stamp = self._tok_handoff(found=False)
        self.fn(obj, 5, 20)
        self.assertEqual([ev["name"] for ev in calls], ["buscar locución", "informativo"])
        self.assertEqual(calls[0]["scheduled"], stamp)
        self.assertTrue(calls[1]["_queue_dispatch"])
        self.assertIsNone(obj._deferred_hourly_announcement)

    def test_inmediato_o_minuto_no_armado_no_buscan_el_archivo(self):
        for deferred, immediate in [(False, False), (True, True)]:
            with self.subTest(deferred=deferred, immediate=immediate):
                obj, _, calls, _ = self._tok_handoff(found=True, deferred=deferred, immediate=immediate)
                self.fn(obj, 5, 20)
                self.assertEqual([ev["name"] for ev in calls], ["informativo"])

    def test_fin_en_otro_deck_lanza_el_evento(self):
        obj, calls = make_self()
        self.fn(obj, 1, 10)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["name"], "ev1")
        self.assertTrue(calls[0]["_queue_dispatch"])
        self.assertEqual(len(obj._pending_scheduled_events), 0)

    def test_fin_de_pista_no_deja_el_programa_en_silencio_por_un_superpuesto(self):
        obj, calls = make_self()
        obj._pending_scheduled_events[0]["kind"] = "Superpuesto"
        self.fn(obj, 1, 10)
        self.assertEqual([ev["name"] for ev in calls], ["_next_track_deck"])
        self.assertEqual(obj._pending_scheduled_events[0]["name"], "ev1")

    def test_cancion_en_otro_deck_no_retiene_el_evento(self):
        # La secuencia exacta del 10 dic 00:00: la lista pasó al deck 5
        # (fundido) mientras el evento esperaba el fin del deck 1: al terminar
        # el deck 1 el evento se lanza igualmente (la música nueva cede).
        obj, calls = make_self(deck5_playing=True)
        self.fn(obj, 1, 10)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["name"], "ev1")
        self.assertTrue(calls[0]["_queue_dispatch"])
        self.assertGreater(calls[0]["_finish_mono"], 0)
        self.assertEqual(len(obj._pending_scheduled_events), 0)

    def test_espera_pendiente_no_lanza(self):
        obj, calls = make_self()
        obj.audio_engine.principal_decks[0].is_playing = True  # deck 1 suena token 10
        self.fn(obj, 1, 99)  # fin de otra pista: la espera sigue
        self.assertEqual(calls, [])
        self.assertEqual(obj._pending_scheduled_events[0]["_wait_for_tracks"], [(1, 10)])

    def test_locucion_horaria_retiene_el_evento_hasta_su_fin(self):
        # La locución horaria y los toks son inevitables (Rubén, 00:33): suenan
        # siempre; el evento NO las desplaza aunque su pista esperada termine.
        obj, calls = make_self()
        deck5 = obj.audio_engine.principal_decks[1]
        deck5.is_playing = True
        obj._automatic_time_playback = (deck5, 20)
        obj._hidden_event_playback = (deck5, 20)
        self.assertEqual(obj._pending_event_dispatch_blocker(), "locución horaria o toks sonando")
        self.fn(obj, 1, 10)  # acaba la pista esperada mientras suena la locución
        self.assertEqual(calls, [])
        self.assertEqual(len(obj._pending_scheduled_events), 1)

    def test_fin_de_la_locucion_lanza_el_evento_pegado(self):
        # Al acabar la locución, el evento sale inmediatamente, antes de la
        # lista (no avanza la pista siguiente).
        obj, calls = make_self()
        deck1 = obj.audio_engine.principal_decks[0]
        obj._automatic_time_playback = (deck1, 10)  # la locución sonaba en deck1
        obj._hidden_event_playback = (deck1, 10)
        obj._pending_scheduled_events[0]["_wait_for_tracks"] = [(1, 10)]
        self.fn(obj, 1, 10)  # fin de la locución
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["name"], "ev1")
        self.assertTrue(calls[0]["_queue_dispatch"])
        self.assertNotIn("_next_track_deck", [c.get("name") for c in calls])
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
        _high_priority_pending=lambda: False,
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


class GapMeasurementTests(unittest.TestCase):
    """El arranque de un evento lanzado al fin de una pista deja en el log el
    tiempo fin de pista -> primer audio (pedido de Rubén para vigilar el
    bache entre la locución horaria y el informativo)."""

    def _run(self, extra_ev):
        played = {}
        made = {}

        def fake_marks(name, log):
            m = {"called": lambda: None, "opened": lambda: None,
                 "started": lambda: made.setdefault("orig_started", True)}
            made["marks"] = m
            return m

        g = dict(NS)
        g.update(
            event_start_marks=fake_marks,
            virtual_spec=lambda p: None,
            os=SimpleNamespace(path=SimpleNamespace(exists=lambda p: True)),
            audio_config=SimpleNamespace(principal_volume=80, emision_use_dsp=False),
        )
        cls = {}
        exec(extract("_execute_event_action"), g, cls)
        obj = SimpleNamespace(
            audio_engine=SimpleNamespace(
                master_bus=SimpleNamespace(remote_previous_transition=None),
                player_sintonias=SimpleNamespace(is_playing=False, stop=lambda: None),
                principal_decks=[],
                player_intro=SimpleNamespace(stop=lambda: None, source_id="intro", is_playing=False),
                player_principal=SimpleNamespace(
                    is_playing=False,
                    play_track=lambda *a, **k: played.update(kwargs=k)),
                stop_principal=lambda: None,
                should_trim_silence=lambda p: False,
                fade_settings={"silence_db": -50, "enabled": False},
            ),
            _silence_timer=SimpleNamespace(stop=lambda: None),
            _intro_timer=SimpleNamespace(stop=lambda: None),
            _crossfading=False,
            _event_m3u_remaining=deque(),
            _set_deck_status=lambda *a: None,
            _resolve_playable_path=lambda p, *a: ("/tmp/x.mp3", False, None),
            _mark_hidden_event=lambda: None,
            _send_event_metadata=lambda ev: None,
            _protect_event=lambda ev, deck: None,
        )
        records = []

        class Handler(logging.Handler):
            def emit(self, record):
                records.append(record.getMessage())

        logger = logging.getLogger("programme")
        handler = Handler()
        logger.addHandler(handler)
        self.addCleanup(logger.removeHandler, handler)
        ev = {"name": "informativo", "action": "Reproducir Archivo de Audio...", "param": "x.mp3"}
        ev.update(extra_ev)
        cls["_execute_event_action"](obj, ev)
        return played, made, records

    def test_registra_fin_a_primer_audio(self):
        played, made, records = self._run({"_finish_mono": time.monotonic()})
        on_started = played["kwargs"]["on_started"]
        on_started()
        self.assertTrue(made.get("orig_started"))
        self.assertTrue(any("fin de pista -> primer audio en" in r for r in records), records)

    def test_sin_marca_no_registra_ni_envuelve(self):
        played, made, records = self._run({})
        self.assertIs(played["kwargs"]["on_started"], made["marks"]["started"])
        made["marks"]["started"]()
        self.assertFalse(any("fin de pista -> primer audio en" in r for r in records), records)


if __name__ == "__main__":
    unittest.main()


class _FakeDatetimeModule:
    """datetime congelado para el tick: solo lo que _on_clock_tick usa."""
    import datetime as _real
    timedelta = _real.timedelta

    class datetime:  # noqa: D401 - shim mínimo
        import datetime as _real

        @classmethod
        def now(cls):
            return cls._real.datetime(2026, 12, 10, 0, 0, 3)


def make_tick_self(started_calls, pending=()):
    from unittest.mock import Mock
    deck1 = SimpleNamespace(deck_num=1, _play_token=10, is_playing=True)
    engine = SimpleNamespace(
        scheduler_paused=False,
        toks_settings={"enabled": False},
        master_bus=SimpleNamespace(),
        scheduled_events=[],
        principal_decks=[deck1],
        player_principal=deck1,
        player_sintonias=SimpleNamespace(deck_num=2, is_playing=False, _play_token=0),
        time_announcement_enabled=True,
        automatic_time_minutes=set(range(60)),
        automatic_time_exclusions=[],
    )
    return SimpleNamespace(
        _m3u_prefetch_at=1e18,
        _prefetch_event_m3u=lambda: None,
        _finish_deferred_hourly_announcement=lambda: False,
        _check_vst_peak_warnings=lambda: None,
        _check_event_recording=lambda: None,
        _update_record_button=lambda: None,
        _check_pending_expiry=lambda: None,
        _check_event_lock=lambda: False,
        _pending_event_dispatch_blocker=lambda: "esperando el fin de otra pista" if pending else "sin eventos",
        _execute_scheduled_event=lambda ev: None,
        _execute_immediate_event=lambda ev: None,
        _check_next_event_warning=lambda: None,
        _check_end_warning=lambda: None,
        _check_ad_warnings=lambda: None,
        _automatic_time_is_playing=lambda: False,
        _refresh_playlist_schedule=lambda: None,
        _start_automatic_hourly_announcement=Mock(side_effect=lambda: started_calls.append("locución") or True),
        _queue_pending_events=lambda evs, front=False: None,
        _programme_track_busy=lambda: True,
        _automatic_remote_busy=lambda: False,
        _silence_timer=SimpleNamespace(isActive=lambda: False),
        _pending_scheduled_events=deque(pending),
        _blocked_events=deque(),
        _dtmf_events=deque(),
        _overlay_decks=[],
        _immediate_fade_active=False,
        _event_lock=False,
        relay_live=False,
        _last_clock_minute=None,
        audio_engine=engine,
    )


class HourlyAnnouncementAlwaysPlaysTests(unittest.TestCase):
    """La locución horaria es inevitable (Rubén, 00:33): arranca SIEMPRE,
    también con eventos en cola o a punto de vencer; el evento sale después."""

    def _tick(self, due, pending=()):
        from unittest.mock import Mock  # noqa: F401
        g = dict(NS)
        g.update(
            datetime=_FakeDatetimeModule,
            native_clock=SimpleNamespace(now=_FakeDatetimeModule.datetime.now, offset_us=lambda: 0),
            json=__import__("json"),
            native_scheduler=SimpleNamespace(
                rules_match=lambda *a, **k: [],
                event_priority=native_scheduler.event_priority,
                order_by_priority=native_scheduler.order_by_priority,
                due_events=lambda events, second, **kwargs: list(due),
            ),
            _prevailing_immediate=lambda evs, now: evs[0],
        )
        cls = {}
        for name in ("_on_clock_tick", "_clock_due_events", "_dispatch_pending_clock_event"):
            exec(extract(name), g, cls)
        started = []
        obj = make_tick_self(started, pending=pending)
        for name, method in cls.items():
            setattr(obj, name, partial(method, obj))
        obj._high_priority_pending = lambda: False
        records = []

        class Handler(logging.Handler):
            def emit(self, record):
                records.append(record.getMessage())

        logger = logging.getLogger("programme")
        handler = Handler()
        logger.addHandler(handler)
        try:
            cls["_on_clock_tick"](obj)
        finally:
            logger.removeHandler(handler)
        return started, records, obj

    def test_evento_a_punto_de_vencer_no_impide_la_locucion(self):
        due = [{"name": "boletín informativo", "action": "Reproducir Archivo de Audio..."}]
        started, records, obj = self._tick(due)
        self.assertEqual(started, ["locución"])

    def test_evento_en_cola_no_impide_la_locucion(self):
        started, records, obj = self._tick([], pending=[{"name": "pendiente"}])
        self.assertEqual(started, ["locución"])

    def test_sin_eventos_la_locucion_arranca(self):
        started, records, obj = self._tick([])
        self.assertEqual(started, ["locución"])


class LocucionWaitBuildTests(unittest.TestCase):
    """Un evento encolado mientras suena la locución horaria/toks espera su fin
    (antes se excluía el deck de la locución de la lista de espera)."""

    def test_espera_incluye_el_deck_de_la_locucion(self):
        g = dict(NS)
        g["_drop_hourly_fade_out_for_events"] = None  # no se usa como global
        cls = {}
        exec(extract("_queue_pending_events"), g, cls)
        deck1 = SimpleNamespace(deck_num=1, _play_token=10, is_playing=True)   # locución
        deck5 = SimpleNamespace(deck_num=5, _play_token=20, is_playing=False)
        engine = SimpleNamespace(
            principal_decks=[deck1, deck5],
            player_sintonias=SimpleNamespace(deck_num=2, _play_token=30, is_playing=False),
        )
        obj = SimpleNamespace(
            _pending_scheduled_events=deque(),
            _automatic_time_playback=(deck1, 10),
            audio_engine=engine,
            _drop_hourly_fade_out_for_events=lambda: False,
            _sort_pending_events_by_priority=lambda: None,
        )
        cls["_queue_pending_events"](obj, [{"name": "ev1"}])
        ev = obj._pending_scheduled_events[0]
        self.assertEqual(ev["_wait_for_tracks"], [(1, 10)])


class TransitionCrossfadeEventTests(unittest.TestCase):
    """Si la pista esperada llega a su solape con el evento ya en cola, el
    evento entra fundido como una canción (no arranca en seco al final, y la
    lista no corta). Secuencia del 10 dic 01:00."""

    def setUp(self):
        self.cls = {}
        for name in ("_transition_ready", "_pending_event_dispatch_blocker", "_hidden_event_active"):
            exec(extract(name), dict(NS, os=__import__("os"), RANDOM_PREFIX="RANDOM:"), self.cls)
        self.fn = self.cls["_transition_ready"]

    def make_obj(self, wait=((1, 10),), pending=True, due_soon=False, hourly_soon=False):
        deck1 = SimpleNamespace(deck_num=1, _play_token=10, is_playing=True)
        deck5 = SimpleNamespace(deck_num=5, _play_token=20, is_playing=False)
        calls = []
        ev = {"name": "boletín informativo", "_wait_for_tracks": list(wait)}
        engine = SimpleNamespace(
            scheduler_paused=False,
            principal_decks=[deck1, deck5],
            player_principal=deck1,
            player_sintonias=SimpleNamespace(deck_num=2, _play_token=30, is_playing=False),
            player_auxiliar=SimpleNamespace(deck_num=3, _play_token=40, is_playing=False),
            player_intro=SimpleNamespace(_play_token=50, is_playing=False),
            fade_settings={"enabled": True, "in": 2.0, "out": 3.0, "overlap": 3.0},
            time_fades={"enabled": True, "overlap": 0.0},
            master_bus=SimpleNamespace(remote_audio=SimpleNamespace(receivers=[])),
        )
        obj = SimpleNamespace(
            _pending_scheduled_events=deque([ev]) if pending else deque(),
            _blocked_events=deque(), _dtmf_events=deque(),
            _automatic_time_playback=None, _hidden_event_playback=None,
            _event_m3u_remaining=deque(), _event_lock=False,
            _immediate_fade_active=False, _dtmf_active=False, relay_live=False,
            _stop_after_track=None, _time_fade_token=None, _programme_deck=1,
            _priority_queue=[], _playing_row=0,
            list_tracks=SimpleNamespace(count=lambda: 5, item=lambda row: "it",
                                        get_item_path=lambda it: "/tmp/cancion.mp3"),
            deck_sintonias_list=SimpleNamespace(count=lambda: 0),
            audio_engine=engine,
            _prune_priority_queue=lambda: None,
            _continue_event_m3u=lambda crossfade=False: False,
            _execute_scheduled_event=lambda ev2: calls.append(ev2),
            _next_track_deck=lambda *a, **k: calls.append({"name": "_next_track_deck"}),
            _play_deck=lambda *a, **k: calls.append({"name": "_play_deck"}),
            _play_sintonias=lambda **k: False,
            _advance_secondary_playlist=lambda n: False,
            _resolve_playable_path=lambda *a, **k: (None, False, "x"),
        )
        cls = self.cls
        obj._pending_event_dispatch_blocker = lambda **k: cls["_pending_event_dispatch_blocker"](obj, **k)
        obj._hidden_event_active = lambda: cls["_hidden_event_active"](obj)
        obj._event_due_soon = lambda seconds: due_soon
        obj._hourly_due_soon = lambda seconds: hourly_soon
        return obj, calls

    def test_evento_en_cola_entra_en_el_solape(self):
        obj, calls = self.make_obj()
        self.fn(obj, 1, 10)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["name"], "boletín informativo")
        self.assertTrue(calls[0]["_crossfade_dispatch"])
        self.assertEqual(len(obj._pending_scheduled_events), 0)

    def test_sin_eventos_la_lista_funde_normal(self):
        obj, calls = self.make_obj(pending=False)
        self.fn(obj, 1, 10)
        self.assertEqual(calls, [{"name": "_next_track_deck"}])

    def test_evento_a_punto_de_vencer_la_lista_no_arranca(self):
        # El caso del 10 dic 01:00: el fundido iba a arrancar la siguiente
        # canción segundos antes de la :00 con el boletín a punto de vencer:
        # la canción ni siquiera debe arrancar (Rubén).
        obj, calls = self.make_obj(pending=False, due_soon=True)
        self.fn(obj, 1, 10)
        self.assertEqual(calls, [])

    def test_la_hora_a_punto_de_entrar_la_lista_no_arranca(self):
        obj, calls = self.make_obj(pending=False, hourly_soon=True)
        self.fn(obj, 1, 10)
        self.assertEqual(calls, [])

    def test_evento_en_cola_no_entra_en_el_solape_si_la_hora_viene_ya(self):
        # Primero los toks/locución completos; el evento sale después, pegado.
        obj, calls = self.make_obj(hourly_soon=True)
        self.fn(obj, 1, 10)
        self.assertEqual(calls, [])
        self.assertEqual(len(obj._pending_scheduled_events), 1)

    def test_evento_que_espera_otra_pista_no_entra(self):
        obj, calls = self.make_obj(wait=((5, 20),))
        self.fn(obj, 1, 10)
        # Espera otra pista: no despacha aquí; sigue el flujo normal de la lista.
        self.assertNotIn("boletín informativo", [c.get("name") for c in calls])


class FadeOutDecksThenTests(unittest.TestCase):
    """El fundido de desplazamiento baja el volumen y para en silencio."""

    def test_baja_volumen_y_ejecuta_after(self):
        timers = []
        fake_qtimer = SimpleNamespace(singleShot=lambda ms, fn: timers.append(fn))
        cls = {}
        exec(extract("_fade_out_decks_then"), dict(NS, QTimer=fake_qtimer), cls)
        deck = SimpleNamespace(deck_num=1, _play_token=10, is_playing=True, volume_pct=80)
        engine = SimpleNamespace(principal_decks=[deck],
                                 player_sintonias=SimpleNamespace(is_playing=False),
                                 player_intro=SimpleNamespace(is_playing=False))
        done = []
        obj = SimpleNamespace(audio_engine=engine)
        cls["_fade_out_decks_then"](obj, 0.05, lambda: done.append(True), decks=[deck])
        self.assertTrue(timers)  # fundido en curso, after aún no
        self.assertEqual(done, [])
        self.assertLess(deck.volume_pct, 80)
        import time as _t
        _t.sleep(0.06)
        while timers and not done:
            timers.pop(0)()
        self.assertEqual(done, [True])
        self.assertEqual(deck.volume_pct, 80)  # volumen restaurado para la próxima pista

    def test_sin_nada_sonando_ejecuta_after_ya(self):
        cls = {}
        exec(extract("_fade_out_decks_then"), dict(NS, QTimer=None), cls)
        engine = SimpleNamespace(principal_decks=[],
                                 player_sintonias=SimpleNamespace(is_playing=False),
                                 player_intro=SimpleNamespace(is_playing=False))
        done = []
        obj = SimpleNamespace(audio_engine=engine)
        cls["_fade_out_decks_then"](obj, 3.0, lambda: done.append(True))
        self.assertEqual(done, [True])


class DueSoonTests(unittest.TestCase):
    """Los vaticinios que impiden arrancar la pista siguiente."""

    def _extract(self, name, due=None, rules=None, now=None):
        g = dict(NS)
        g["datetime"] = now or _FakeDatetimeModule
        g["native_clock"] = SimpleNamespace(now=g["datetime"].datetime.now)
        g["native_scheduler"] = SimpleNamespace(
            due_events=lambda events, second, prev: list(due or []),
            rules_match=lambda *a, **k: list(rules or []),
        )
        cls = {}
        exec(extract(name), g, cls)
        return cls[name]

    def test_event_due_soon(self):
        fn = self._extract("_event_due_soon", due=[{"name": "boletín"}])
        obj = SimpleNamespace(audio_engine=SimpleNamespace(scheduled_events=[{}]))
        self.assertTrue(fn(obj, 5.0))

    def test_event_due_soon_superpuesto_no_cuenta(self):
        fn = self._extract("_event_due_soon", due=[{"name": "cuña", "kind": "Superpuesto"}])
        obj = SimpleNamespace(audio_engine=SimpleNamespace(scheduled_events=[{}]))
        self.assertFalse(fn(obj, 5.0))

    def test_event_due_soon_sin_eventos(self):
        fn = self._extract("_event_due_soon", due=[])
        obj = SimpleNamespace(audio_engine=SimpleNamespace(scheduled_events=[]))
        self.assertFalse(fn(obj, 5.0))

    def test_hourly_due_soon_locucion_en_el_cambio_de_minuto(self):
        # Reloj fijo: 00:59:58; en 5 s entra la locución de la :00.
        class _Fake58(_FakeDatetimeModule):
            class datetime(_FakeDatetimeModule.datetime):
                @classmethod
                def now(cls):
                    return cls._real.datetime(2026, 12, 10, 0, 59, 58)

        fn = self._extract("_hourly_due_soon", now=_Fake58)
        engine = SimpleNamespace(
            toks_settings={"enabled": False},
            time_announcement_enabled=True,
            automatic_time_minutes={0},
            automatic_time_exclusions=[],
        )
        self.assertTrue(fn(SimpleNamespace(audio_engine=engine), 5.0))
        self.assertFalse(fn(SimpleNamespace(audio_engine=engine), 1.0))

    def test_hourly_due_soon_toks_en_el_segundo_55(self):
        # Reloj fijo: 00:59:58 -> en la ventana no está el :55 de ese minuto,
        # pero sí si el reloj marca :53. Segunda ventana lo cruza.
        class _Fake53(_FakeDatetimeModule):
            class datetime(_FakeDatetimeModule.datetime):
                @classmethod
                def now(cls):
                    return cls._real.datetime(2026, 12, 10, 0, 59, 53)

        fn = self._extract("_hourly_due_soon", now=_Fake53)
        engine = SimpleNamespace(
            toks_settings={"enabled": True, "hour": True, "half": True, "exclusions": []},
            time_announcement_enabled=False,
            automatic_time_minutes=set(),
            automatic_time_exclusions=[],
        )
        self.assertTrue(fn(SimpleNamespace(audio_engine=engine), 5.0))

    def test_hourly_due_soon_toks_desactivados_por_regla(self):
        class _Fake53(_FakeDatetimeModule):
            class datetime(_FakeDatetimeModule.datetime):
                @classmethod
                def now(cls):
                    return cls._real.datetime(2026, 12, 10, 0, 59, 53)

        fn = self._extract("_hourly_due_soon", now=_Fake53,
                           rules=[{"mode": "Desactivar toks horarios"}])
        engine = SimpleNamespace(
            toks_settings={"enabled": True, "hour": True, "half": True, "exclusions": []},
            time_announcement_enabled=False,
            automatic_time_minutes=set(),
            automatic_time_exclusions=[],
        )
        self.assertFalse(fn(SimpleNamespace(audio_engine=engine), 5.0))
