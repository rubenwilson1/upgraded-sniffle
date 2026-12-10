import ast
import math
import re
import unittest
from types import SimpleNamespace


SRC = open("main_app.py", encoding="utf-8").read()
STREAM_SRC = open("stream_manager.py", encoding="utf-8").read()


def extract(name, src=SRC, module_level=False):
    tree = ast.parse(src)
    if module_level:
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name == name:
                return compile(ast.Module(body=[node], type_ignores=[]), "<x>", "exec")
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            for item in node.body:
                if isinstance(item, ast.FunctionDef) and item.name == name:
                    return compile(ast.Module(body=[item], type_ignores=[]), "<x>", "exec")
    raise AssertionError(name)


def load_module_fn(name, src=SRC, extra=None):
    g = {"math": math}
    if extra:
        g.update(extra)
    exec(extract(name, src=src, module_level=True), g)
    return g[name]


class FakeTime:
    def __init__(self, now=1000.0):
        self._now = now

    def monotonic(self):
        return self._now

    def advance(self, seconds):
        self._now += seconds


class FakeTimer:
    def __init__(self):
        self.pending = []

    def singleShot(self, ms, fn):
        self.pending.append((ms, fn))


class EnvelopeShapeTests(unittest.TestCase):
    """fade_envelope_shape reproduce las curvas de player_fade_inplace del motor."""

    def setUp(self):
        self.fn = load_module_fn("fade_envelope_shape")

    def test_lineal(self):
        self.assertAlmostEqual(self.fn(0.5, "linear"), 0.5)
        self.assertAlmostEqual(self.fn(0.0, "linear"), 0.0)
        self.assertAlmostEqual(self.fn(1.0, "linear"), 1.0)

    def test_curvas_del_motor(self):
        e = 0.5
        self.assertAlmostEqual(self.fn(e, "power"), math.sin(e * (math.pi / 2)))
        self.assertAlmostEqual(self.fn(e, "log"), math.log10(1 + 9 * e))
        self.assertAlmostEqual(self.fn(e, "fast"), e * e)
        self.assertAlmostEqual(self.fn(e, "smooth"), e * e * (3 - 2 * e))

    def test_desconocida_es_lineal_y_recorta(self):
        self.assertAlmostEqual(self.fn(0.3, "otra"), 0.3)
        self.assertAlmostEqual(self.fn(1.7, "fast"), 1.0)
        self.assertAlmostEqual(self.fn(-0.2, "fast"), 0.0)


class FadeOutDecksCurveTests(unittest.TestCase):
    """La rampa de desplazamiento sigue la curva configurada, no siempre lineal."""

    def _run(self, curve):
        fake_time = FakeTime()
        timer = FakeTimer()
        g = {"time": fake_time, "QTimer": timer,
             "fade_envelope_shape": load_module_fn("fade_envelope_shape")}
        exec(extract("_fade_out_decks_then"), g)
        deck = SimpleNamespace(deck_num=1, _play_token=7, is_playing=True, volume_pct=80)
        obj = SimpleNamespace(audio_engine=SimpleNamespace(principal_decks=[deck]))
        done = []
        g["_fade_out_decks_then"](obj, 10.0, lambda: done.append(True),
                                  decks=[deck], curve=curve)
        fake_time.advance(5.0)  # mitad del fundido: queda un 50% lineal
        timer.pending.pop(0)[1]()
        return deck.volume_pct

    def test_curva_fast_a_mitad_es_la_mitad_al_cuadrado(self):
        self.assertAlmostEqual(self._run("fast"), 80 * 0.25)

    def test_curva_lineal_a_mitad_es_la_mitad(self):
        self.assertAlmostEqual(self._run("linear"), 80 * 0.5)

    def test_sin_curva_es_lineal_como_antes(self):
        fake_time = FakeTime()
        timer = FakeTimer()
        g = {"time": fake_time, "QTimer": timer,
             "fade_envelope_shape": load_module_fn("fade_envelope_shape")}
        exec(extract("_fade_out_decks_then"), g)
        deck = SimpleNamespace(deck_num=1, _play_token=7, is_playing=True, volume_pct=80)
        obj = SimpleNamespace(audio_engine=SimpleNamespace(principal_decks=[deck]))
        g["_fade_out_decks_then"](obj, 10.0, lambda: None, decks=[deck])
        fake_time.advance(5.0)
        timer.pending.pop(0)[1]()
        self.assertAlmostEqual(deck.volume_pct, 40.0)


class SourceWiringTests(unittest.TestCase):
    """Los llamadores pasan la curva configurada y la entrada sobre
    retransmisión usa la pausa con fundido."""

    def _method(self, name):
        match = re.search(rf"\n    def {name}\(self[^\n]*\n(.*?)(?=\n    def |\nclass |\Z)",
                          SRC, re.S)
        self.assertIsNotNone(match, name)
        return match.group(1)

    def test_stop_decks_with_fade_pasa_la_curva_global(self):
        body = self._method("_stop_decks_with_fade")
        self.assertIn('curve=fades.get("curve", "linear")', body)

    def test_parada_manual_pasa_la_curva_global(self):
        self.assertIn('self._fade_out_decks_then(_stop_seconds, self.audio_engine.stop_principal, decks=_stop_playing, curve=_stop_fades.get("curve", "linear"))', SRC)

    def test_cambio_sintonias_pasa_la_curva_global(self):
        self.assertIn('curve=_fades.get("curve", "linear")', SRC)

    def test_evento_sobre_retransmision_usa_pausa_con_fundido(self):
        body = self._method("_execute_scheduled_event")
        self.assertIn("self._pause_relay_for_event()", body)
        self.assertNotIn("self.relay.local_break.set()", body)

    def test_dtmf_break_sigue_en_seco(self):
        # El corte por tono del remoto no cambia: la emisora remota ya fundió.
        body = self._method("_dtmf_break")
        self.assertIn("self.relay.local_break.set()", body)


class PauseRelayForEventTests(unittest.TestCase):
    """_pause_relay_for_event: con fundidos baja el relay con fundido; sin
    fundidos, lo pausa en el acto como antes."""

    def _load(self):
        timer = FakeTimer()
        g = {"QTimer": timer}
        exec(extract("_pause_relay_for_event"), g)
        exec(extract("_clear_relay_source_if_paused"), g)
        return g, timer

    def _obj(self, g, enabled, out):
        bus = SimpleNamespace(cleared=[])
        bus.clear_source = bus.cleared.append
        relay = SimpleNamespace(pause_calls=[], local_break=SimpleNamespace(
            set=lambda: None, clear=lambda: None, is_set=lambda: False))
        relay.pause_stream = lambda s: relay.pause_calls.append(s) or True
        engine = SimpleNamespace(fade_settings={"enabled": enabled, "out": out},
                                 master_bus=bus)
        obj = SimpleNamespace(audio_engine=engine, relay=relay, _bus=bus)
        obj._clear_relay_source_if_paused = lambda: g["_clear_relay_source_if_paused"](obj)
        return obj

    def test_con_fundidos_pausa_con_fundido_sin_corte(self):
        g, timer = self._load()
        obj = self._obj(g, enabled=True, out=2.5)
        g["_pause_relay_for_event"](obj)
        self.assertEqual(obj.relay.pause_calls, [2.5])
        self.assertEqual(obj._bus.cleared, [])  # el relay funde: no se corta ya
        self.assertEqual(len(timer.pending), 1)
        self.assertEqual(timer.pending[0][0], 2900)

    def test_sin_fundidos_pausa_en_el_acto(self):
        g, _timer = self._load()
        obj = self._obj(g, enabled=False, out=2.5)
        g["_pause_relay_for_event"](obj)
        self.assertEqual(obj.relay.pause_calls, [])
        self.assertEqual(obj._bus.cleared, ["relay"])

    def test_si_el_fundido_no_arranca_pausa_en_el_acto(self):
        g, _timer = self._load()
        obj = self._obj(g, enabled=True, out=2.5)
        obj.relay.pause_stream = lambda s: False
        g["_pause_relay_for_event"](obj)
        self.assertEqual(obj._bus.cleared, ["relay"])

    def test_clear_diferido_solo_si_sigue_pausado(self):
        g, _timer = self._load()
        paused = {"v": True}
        lb = SimpleNamespace(is_set=lambda: paused["v"])
        bus = SimpleNamespace(cleared=[])
        bus.clear_source = bus.cleared.append
        obj = SimpleNamespace(relay=SimpleNamespace(local_break=lb),
                              audio_engine=SimpleNamespace(master_bus=bus))
        g["_clear_relay_source_if_paused"](obj)
        self.assertEqual(bus.cleared, ["relay"])
        paused["v"] = False  # el evento acabó y el relay ya se reanudó
        g["_clear_relay_source_if_paused"](obj)
        self.assertEqual(bus.cleared, ["relay"])


class StreamPauseTests(unittest.TestCase):
    """pause_stream del gestor de retransmisión: solo funde en directo y una vez."""

    def _manager(self, alive=True, ready=True, local_break=False, stop=False,
                 fade_req=False, pause_req=False):
        import threading
        thread = SimpleNamespace(is_alive=lambda: alive)
        ev = lambda v: SimpleNamespace(is_set=lambda: v, set=lambda: None, clear=lambda: None)
        m = SimpleNamespace(thread=thread, ready=ev(ready),
                            local_break=ev(local_break), stop_event=ev(stop),
                            _fade_requested=ev(fade_req), _pause_requested=ev(pause_req),
                            _pause_frames=0, _pause_total=0)
        g = {"threading": threading}
        exec(extract("pause_stream", src=STREAM_SRC), g)
        return m, g["pause_stream"]

    def test_en_directo_arranca_el_fundido(self):
        m, fn = self._manager()
        self.assertTrue(fn(m, 2.0))
        self.assertEqual(m._pause_total, 2 * 44100)

    def test_sin_hilo_o_sin_directo_no_funde(self):
        m, fn = self._manager(alive=False)
        self.assertFalse(fn(m, 2.0))
        m, fn = self._manager(ready=False)
        self.assertFalse(fn(m, 2.0))

    def test_ya_pausado_o_parando_no_funde(self):
        m, fn = self._manager(local_break=True)
        self.assertFalse(fn(m, 2.0))
        m, fn = self._manager(stop=True)
        self.assertFalse(fn(m, 2.0))

    def test_no_duplica_fundidos(self):
        m, fn = self._manager(fade_req=True)
        self.assertFalse(fn(m, 2.0))
        m, fn = self._manager(pause_req=True)
        self.assertFalse(fn(m, 2.0))

    def test_sin_segundos_no_funde(self):
        m, fn = self._manager()
        self.assertFalse(fn(m, 0))


class StreamLoopPauseSourceTests(unittest.TestCase):
    """El bucle de retransmisión aplica el fundido de pausa y activa
    local_break al completarlo."""

    def test_bucle_aplica_relay_fade_al_pausar(self):
        self.assertIn("pausing = self._pause_requested.is_set()", STREAM_SRC)
        self.assertIn("relay_fade_inplace(audio, remaining, self._pause_total)", STREAM_SRC)

    def test_bucle_activa_local_break_al_completar(self):
        idx = STREAM_SRC.index("pausing and self._pause_frames == 0")
        segment = STREAM_SRC[idx:idx + 300]
        self.assertIn("self.local_break.set()", segment)


if __name__ == "__main__":
    unittest.main()
