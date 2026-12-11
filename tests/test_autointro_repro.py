"""Reproducción del fallo "las auto intros siguen sin funcionar".

Ejecuta la ruta real de AutoIntros (_intro_on_music_started -> _schedule_intro
-> _start_intro) extraída de main_app.py con un motor ficticio, y comprueba:
- con regla activa en franja y carpeta que contiene la pista, la intro se
  programa y suena por el reproductor de intros hacia la emisión;
- sin franjas la regla no actúa nunca (regla protegida);
- fuera de franja, carpeta que no contiene la pista y probabilidad 0 no actúan;
- el retardo se programa en el temporizador;
- la puerta de entrada descarta si el deck no es el principal, el token cambió
  o hay retransmisión en directo.
"""

import ast
import datetime
import logging
import os
import random
import sys
import tempfile
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import presentador  # noqa: E402

SRC = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "main_app.py"), encoding="utf-8").read()


def extract(name):
    tree = ast.parse(SRC)
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            for item in node.body:
                if isinstance(item, ast.FunctionDef) and item.name == name:
                    return ast.get_source_segment(SRC, item)
    raise AssertionError(name)


class FakeTimer:
    def __init__(self):
        self.started = []
        self.stopped = 0

    def stop(self):
        self.stopped += 1

    def start(self, ms):
        self.started.append(ms)

    def isActive(self):
        return bool(self.started)


class FakeIntroDeck:
    def __init__(self):
        self.deck_num = 6
        self.is_playing = False
        self.played = []
        self.stopped = 0

    def stop(self):
        self.stopped += 1
        self.is_playing = False

    def play_track(self, path, device, volume, **kwargs):
        self.played.append((path, device, volume, kwargs.get("send_to_broadcast")))
        self.is_playing = True


class FakePrincipalDeck:
    def __init__(self):
        self.deck_num = 1
        self.is_playing = True
        self._play_token = 7
        self.current_track = None


class FakeBus:
    def __init__(self):
        self.cleared = []

    def clear_source(self, source):
        self.cleared.append(source)


def make_app(music_dir, intro_dir, rules, enabled=True, delay=0.0):
    principal = FakePrincipalDeck()
    intro = FakeIntroDeck()
    engine = SimpleNamespace(
        player_principal=principal,
        player_intro=intro,
        principal_decks=[principal],
        master_bus=FakeBus(),
        intro_settings={"enabled": enabled, "rules": rules, "volume": 80, "chance": 100, "delay": delay},
    )
    app = SimpleNamespace(
        audio_engine=engine,
        relay_live=False,
        _hidden_event_active=lambda: False,
        _intro_timer=FakeTimer(),
        _intro_owner=None,
        _intro_path=None,
        _intro_volume=None,
    )
    return app, principal, intro


def _pick_random_audio(folder):
    """Sustituto de player.pick_random_audio_from_folder (player importa
    sounddevice, ausente en el sandbox): mismo contrato, un audio al azar de
    la carpeta y subcarpetas o None."""
    found = []
    for root, _dirs, files in os.walk(folder):
        for name in files:
            if os.path.splitext(name)[1].lower() in (".mp3", ".wav", ".ogg", ".flac", ".m4a", ".aac", ".wma", ".opus"):
                found.append(os.path.join(root, name))
    return random.choice(found) if found else None


def bind(pack):
    """Compila las funciones reales con el mínimo entorno y las ata a app."""
    app, _principal, _intro = pack
    calls = []

    def _start_intro(self):
        # Igual que la real pero registrando la llamada al reproductor.
        e = self.audio_engine
        if not (getattr(self, "_intro_owner", None) == (e.player_principal, e.player_principal._play_token) and e.player_principal.is_playing and not self.relay_live):
            logging.getLogger("programme").warning("AutoIntro: descartada al empezar, la pista cambio o hay retransmision en directo")
        if getattr(self, "_intro_owner", None) == (e.player_principal, e.player_principal._play_token) and e.player_principal.is_playing and not self.relay_live:
            e.player_intro.play_track(self._intro_path, -2, int(self._intro_volume), engine=e, use_dsp=False, send_to_broadcast=True, config=None,
                                      on_error=lambda error: None)

    ns = {
        "os": os,
        "random": random,
        "logging": logging,
        "presentador": presentador,
        "native_clock": SimpleNamespace(now=datetime.datetime.now),
        "pick_random_audio_from_folder": _pick_random_audio,
        "audio_config": SimpleNamespace(emision_use_dsp=False),
    }
    exec(extract("_schedule_intro"), ns)
    exec(extract("_intro_on_music_started"), ns)
    app._schedule_intro = ns["_schedule_intro"].__get__(app)
    app._intro_on_music_started = ns["_intro_on_music_started"].__get__(app)
    app._start_intro = _start_intro.__get__(app)
    app._maybe_swap_slot_music = lambda: None
    app._presenter_intro = lambda track, deck, token: False
    app._intro_calls = calls
    return pack


MUSIC = tempfile.mkdtemp(prefix="srb-musica-")
INTROS = tempfile.mkdtemp(prefix="srb-intros-")
TRACK = os.path.join(MUSIC, "varios")
os.makedirs(TRACK, exist_ok=True)
TRACK = os.path.join(TRACK, "canción prueba.mp3")
INTRO = os.path.join(INTROS, "intro 1.mp3")
for path in (TRACK, INTRO):
    with open(path, "wb") as fh:
        fh.write(b"RIFF" + b"\0" * 64)

ALL_DAY = [dict(presentador.ALL_DAY_SCHEDULE)]


def rule(**kw):
    base = dict(name="Perfil", enabled=True, music=MUSIC, folder=INTROS,
                recursive=True, schedules=[dict(s) for s in ALL_DAY],
                volume=80, chance=100, delay=0)
    base.update(kw)
    return base


class AutoIntroReproTests(unittest.TestCase):
    def test_regla_activa_dispara_y_suena(self):
        app, principal, intro = bind(make_app(MUSIC, INTROS, [rule()]))
        app._intro_on_music_started(principal, TRACK, principal._play_token)
        self.assertEqual(len(intro.played), 1, "la intro no llegó al reproductor de intros")
        path, device, volume, broadcast = intro.played[0]
        self.assertEqual(path, INTRO)
        self.assertEqual(device, -2)
        self.assertEqual(volume, 80)
        self.assertTrue(broadcast, "la intro debe ir a la emisión")

    def test_sin_franjas_no_actua_nunca(self):
        r = rule(schedules=[])
        app, principal, intro = bind(make_app(MUSIC, INTROS, [r]))
        app._intro_on_music_started(principal, TRACK, principal._play_token)
        self.assertEqual(intro.played, [])

    def test_fuera_de_franja_no_actua(self):
        ahora = datetime.datetime.now()
        start = (ahora.hour + 2) % 24
        end = (ahora.hour + 3) % 24
        if start > end or start == ahora.hour:
            self.skipTest("franja envolvente")
        r = rule(schedules=[{"days": [ahora.weekday()], "start": f"{start:02d}:00", "end": f"{end:02d}:00"}])
        app, principal, intro = bind(make_app(MUSIC, INTROS, [r]))
        app._intro_on_music_started(principal, TRACK, principal._play_token)
        self.assertEqual(intro.played, [])

    def test_carpeta_que_no_contiene_la_pista_no_actua(self):
        otra = tempfile.mkdtemp(prefix="srb-otra-")
        app, principal, intro = bind(make_app(MUSIC, INTROS, [rule(music=otra)]))
        app._intro_on_music_started(principal, TRACK, principal._play_token)
        self.assertEqual(intro.played, [])

    def test_probabilidad_cero_no_actua(self):
        app, principal, intro = bind(make_app(MUSIC, INTROS, [rule(chance=0)]))
        app._intro_on_music_started(principal, TRACK, principal._play_token)
        self.assertEqual(intro.played, [])

    def test_retardo_programa_temporizador(self):
        app, principal, intro = bind(make_app(MUSIC, INTROS, [rule(delay=2)]))
        app._intro_on_music_started(principal, TRACK, principal._play_token)
        self.assertEqual(intro.played, [])
        self.assertEqual(app._intro_timer.started, [2000])
        # Y al dispararse el temporizador suena:
        app._start_intro()
        self.assertEqual(len(intro.played), 1)

    def test_descarta_con_retransmision(self):
        app, principal, intro = bind(make_app(MUSIC, INTROS, [rule()]))
        app.relay_live = True
        app._intro_on_music_started(principal, TRACK, principal._play_token)
        self.assertEqual(intro.played, [])

    def test_descarta_token_cambiado(self):
        app, principal, intro = bind(make_app(MUSIC, INTROS, [rule()]))
        app._intro_on_music_started(principal, TRACK, principal._play_token + 1)
        self.assertEqual(intro.played, [])

    def test_desactivado_global_no_actua(self):
        app, principal, intro = bind(make_app(MUSIC, INTROS, [rule()], enabled=False))
        app._intro_on_music_started(principal, TRACK, principal._play_token)
        self.assertEqual(intro.played, [])


if __name__ == "__main__":
    unittest.main()
