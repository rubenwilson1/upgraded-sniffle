import re
import unittest


class HourlyEventCrossfadeTests(unittest.TestCase):
    """Tras la locución horaria, un evento en cola debe arrancar en solape en el
    otro deck de Principal (como una canción), no al final con arranque en frío."""

    def setUp(self):
        self.src = open("main_app.py", encoding="utf-8").read()

    def _method(self, name):
        match = re.search(rf"\n    def {name}\(self[^\n]*\n(.*?)(?=\n    def |\nclass |\Z)",
                          self.src, re.S)
        self.assertIsNotNone(match, name)
        return match.group(1)

    def test_transition_ready_desenvia_eventos_en_solape(self):
        body = self._method("_transition_ready")
        self.assertIn("_crossfade_dispatch=True", body)
        hourly_branch = body.index('if hourly and deck_num == e.player_principal.deck_num')
        self.assertLess(body.index("_crossfade_dispatch=True"), hourly_branch)

    def test_evento_en_solape_no_se_recuela_por_pista_ocupada(self):
        body = self._method("_execute_scheduled_event")
        self.assertIn('not ev.get("_crossfade_dispatch")', body)

    def test_evento_en_solape_cambia_de_deck_en_lugar_de_parar(self):
        body = self._method("_execute_event_action")
        idx = body.index("elif self._crossfading:")
        tail = body[idx:idx + 900]
        self.assertIn("e.player_principal = next(deck for deck in e.principal_decks", tail)

    def test_desplazamiento_con_evento_en_cola_va_con_fundido(self):
        # El caso del 10 dic 01:00: la siguiente pista ya había arrancado en el
        # otro deck cuando salta el evento: baja con fundido, no se corta.
        body = self._method("_execute_event_action")
        self.assertIn('ev.get("_queue_dispatch")', body)
        self.assertIn('self._fade_out_decks_then(seconds, _stop_displaced, decks=displaced, curve=fades.get("curve", "linear"))', body)
        self.assertIn("e.player_principal = free", body)


if __name__ == "__main__":
    unittest.main()
