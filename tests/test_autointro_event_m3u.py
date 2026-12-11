"""AutoIntros en las listas M3U lanzadas por evento.

Rubén probó las Auto intros con un evento que reproduce un M3U y nunca
sonaron: esa ruta no emitía intro_music_started, así que ni el Presentador ni
las AutoIntros veían las pistas. Estas pruebas ejecutan la ruta real extraída
de main_app.py (_event_m3u_started_marks, _continue_event_m3u y
_intro_on_music_started) con un motor ficticio y comprueban:

- la primera pista del M3U (marca de inicio envuelta) emite la señal;
- cada pista siguiente del M3U emite la señal con su deck y token;
- con regla activa en franja y carpeta que contiene la pista, la intro suena
  por el reproductor de intros hacia la emisión, con el evento oculto activo;
- durante un evento oculto no se cambia la música de la Lista Principal
  (la franja del locutor solo reordena la lista fuera de eventos).
"""

import ast
import datetime
import logging
import os
import sys
import tempfile
import types
import unittest
from collections import deque
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import presentador  # noqa: E402
from test_autointro_repro import (  # noqa: E402
    FakeTimer,
    _pick_random_audio,
    bind,
    extract,
    make_app,
    rule,
    INTROS,
    MUSIC,
)

SRC = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "main_app.py"), encoding="utf-8").read()

EVENT_MUSIC = tempfile.mkdtemp(prefix="srb-musica-evento-")
EVENT_TRACK = os.path.join(EVENT_MUSIC, "tema evento.mp3")
with open(EVENT_TRACK, "wb") as fh:
    fh.write(b"RIFF" + b"\0" * 64)


class FakeSignal:
    def __init__(self):
        self.emitted = []

    def emit(self, *args):
        self.emitted.append(args)


class FakeEventDeck:
    """Deck de Principal que graba la llamada y permite simular el inicio."""

    def __init__(self, deck_num=1):
        self.deck_num = deck_num
        self.is_playing = True
        self._play_token = 100 + deck_num
        self.current_track = None
        self.calls = []

    def play_track(self, path, device, volume, **kwargs):
        self.calls.append((path, kwargs))
        self.current_track = path

    def simulate_started(self):
        """El motor confirma que la pista empezó a sonar."""
        self.calls[-1][1]["on_started"]()


class FakeEventEngine:
    def __init__(self):
        self.deck1 = FakeEventDeck(1)
        self.deck2 = FakeEventDeck(5)
        self.player_principal = self.deck1
        self.principal_decks = [self.deck1, self.deck2]


def bind_event_route():
    """Compila las funciones reales de la ruta M3U de eventos con un motor
    ficticio y las ata a una app mínima."""
    engine = FakeEventEngine()
    app = SimpleNamespace(
        audio_engine=engine,
        intro_music_started=FakeSignal(),
        _event_m3u_remaining=deque(),
        _event_recording_owners={},
        _event_lock=None,
        _hidden_event_playback=None,
        _resolve_playable_path=lambda raw, *a: (raw, False, None),
        _event_track_fades=lambda path: {},
        _mark_hidden_event=lambda: setattr(app, "_hidden_event_playback", {"evento": True}),
    )
    ns = {
        "os": os,
        "audio_config": SimpleNamespace(principal_volume=80, emision_use_dsp=False),
        "virtual_spec": lambda path: None,
    }
    exec(extract("_event_m3u_started_marks"), ns)
    exec(extract("_continue_event_m3u"), ns)
    app._event_m3u_started_marks = ns["_event_m3u_started_marks"].__get__(app)
    app._continue_event_m3u = ns["_continue_event_m3u"].__get__(app)
    return app, engine


class EventM3UAutoIntroTests(unittest.TestCase):
    def test_primera_pista_m3u_emite_la_senal(self):
        app, engine = bind_event_route()
        marks_called = []
        marks = {"called": lambda: marks_called.append("called"),
                 "opened": lambda: None,
                 "started": lambda: marks_called.append("started")}
        app._event_m3u_started_marks(marks, engine.player_principal, EVENT_TRACK)
        marks["started"]()
        self.assertEqual(marks_called, ["started"], "la marca original debe seguir ejecutándose")
        self.assertEqual(app.intro_music_started.emitted,
                         [(engine.deck1, EVENT_TRACK, engine.deck1._play_token)])

    def test_continuacion_m3u_emite_la_senal(self):
        app, engine = bind_event_route()
        app._event_m3u_remaining = deque([EVENT_TRACK, os.path.join(EVENT_MUSIC, "segunda.mp3")])
        self.assertTrue(app._continue_event_m3u())
        path, kwargs = engine.deck1.calls[-1]
        self.assertEqual(path, EVENT_TRACK)
        self.assertIn("on_started", kwargs, "la continuación del M3U debe avisar del inicio")
        engine.deck1.simulate_started()
        self.assertEqual(app.intro_music_started.emitted,
                         [(engine.deck1, EVENT_TRACK, engine.deck1._play_token)])

    def test_continuacion_con_solape_usa_el_otro_deck(self):
        app, engine = bind_event_route()
        app._event_m3u_remaining = deque([EVENT_TRACK])
        self.assertTrue(app._continue_event_m3u(crossfade=True))
        self.assertIs(engine.player_principal, engine.deck2)
        engine.deck2.simulate_started()
        self.assertEqual(app.intro_music_started.emitted,
                         [(engine.deck2, EVENT_TRACK, engine.deck2._play_token)])

    def test_la_senal_dispara_la_intro_con_evento_oculto_activo(self):
        """Cadena completa: señal de la ruta M3U -> _intro_on_music_started
        real -> _schedule_intro real -> intro al aire, con evento oculto."""
        app, principal, intro = bind(make_app(EVENT_MUSIC, INTROS, [rule(music=EVENT_MUSIC)]))
        app._hidden_event_active = lambda: True
        app._intro_on_music_started(principal, EVENT_TRACK, principal._play_token)
        self.assertEqual(len(intro.played), 1, "la intro del evento M3U no llegó al aire")
        self.assertTrue(intro.played[0][3], "la intro debe ir a la emisión")

    def test_evento_oculto_no_reordena_la_lista_principal(self):
        app, principal, intro = bind(make_app(EVENT_MUSIC, INTROS, [rule(music=EVENT_MUSIC)]))
        swaps = []
        app._maybe_swap_slot_music = lambda: swaps.append(1)
        app._hidden_event_active = lambda: True
        app._intro_on_music_started(principal, EVENT_TRACK, principal._play_token)
        self.assertEqual(swaps, [], "durante un evento no se cambia la música de la Lista Principal")
        app._hidden_event_active = lambda: False
        app._intro_on_music_started(principal, EVENT_TRACK, principal._play_token)
        self.assertEqual(swaps, [1], "fuera de evento la franja del locutor sigue pudiendo reordenar la lista")

    def test_presenter_sigue_teniendo_prioridad_en_eventos(self):
        """Si el Presentador habla (regla que no excluye eventos de música),
        la AutoIntro no se superpone: la prioridad existente se conserva."""
        app, principal, intro = bind(make_app(EVENT_MUSIC, INTROS, [rule(music=EVENT_MUSIC)]))
        app._hidden_event_active = lambda: True
        app._presenter_intro = lambda track, deck, token: True
        app._intro_on_music_started(principal, EVENT_TRACK, principal._play_token)
        self.assertEqual(intro.played, [], "la AutoIntro no debe sonar encima del Presentador")


if __name__ == "__main__":
    unittest.main()
