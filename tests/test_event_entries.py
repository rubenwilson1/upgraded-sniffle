import ast
import textwrap
import unittest
from types import SimpleNamespace

ROLE = 1000 + 31
PLAYED = 1000 + 32


def _load():
    src = open("main_app.py", encoding="utf-8").read()
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "_drop_played_event_entry":
            ns = {}
            exec(textwrap.dedent(ast.get_source_segment(src, node)), ns)
            return ns["_drop_played_event_entry"]
    raise AssertionError("falta _drop_played_event_entry")


drop = _load()


class FakeItem:
    def __init__(self, name, event=False, played=False):
        self.name, self.d = name, {ROLE: event, PLAYED: played}
    def data(self, role):
        return self.d.get(role)


class FakeList:
    def __init__(self, items):
        self.items = items
        self.cur = 0
    def item(self, i):
        return self.items[i]
    def takeItem(self, i):
        return self.items.pop(i)
    def setCurrentRow(self, i):
        self.cur = i


def build(spec, playing, cur=None):
    items = [FakeItem(n, e, p) for n, e, p in spec]
    w = SimpleNamespace(list_tracks=FakeList(items), _playing_row=playing,
                        EVENT_ENTRY_ROLE=ROLE, EVENT_PLAYED_ROLE=PLAYED)
    count, row = drop(w, len(items), playing if cur is None else cur)
    return w, count, row, [i.name for i in w.list_tracks.items]


class EntradasDeEvento(unittest.TestCase):
    def test_sonando_al_terminar_se_quita_y_sigue_la_siguiente(self):
        w, count, row, names = build([("a", 0, 0), ("ev", 1, 1), ("b", 0, 0)], 1)
        self.assertEqual((names, count), (["a", "b"], 2))
        self.assertEqual(names[(row + 1) % count], "b")

    def test_primera_fila_da_la_vuelta(self):
        w, count, row, names = build([("ev", 1, 1), ("a", 0, 0), ("b", 0, 0)], 0)
        self.assertEqual(names[(row + 1) % count], "a")

    def test_ya_sonada_y_saltada_se_quita_aunque_no_suene(self):
        # se saltó a otra pista con el evento ya sonado: desaparece y la fila actual se reajusta
        w, count, row, names = build([("ev", 1, 1), ("a", 0, 0), ("b", 0, 0)], 2)
        self.assertEqual((names, row, w._playing_row), (["a", "b"], 1, 1))

    def test_parar_quita_la_sonada(self):
        w, count, row, names = build([("a", 0, 0), ("ev", 1, 1)], -1, cur=1)
        self.assertEqual(names, ["a"])

    def test_pendiente_sin_sonar_se_queda_para_sonar(self):
        w, count, row, names = build([("a", 0, 0), ("ev", 1, 0), ("b", 0, 0)], 0)
        self.assertEqual(names, ["a", "ev", "b"])

    def test_varias_acumuladas_se_quitan(self):
        w, count, row, names = build([("e1", 1, 1), ("a", 0, 0), ("e2", 1, 1), ("b", 0, 0)], 3)
        self.assertEqual(names, ["a", "b"])
        self.assertEqual(w._playing_row, 1)

    def test_pista_normal_se_queda(self):
        w, count, row, names = build([("a", 0, 0), ("b", 0, 0)], 0)
        self.assertEqual((count, row, names), (2, 0, ["a", "b"]))

    def test_lista_solo_con_evento_queda_vacia(self):
        w, count, row, names = build([("ev", 1, 1)], 0)
        self.assertEqual((count, row, names), (0, -1, []))


class Codigo(unittest.TestCase):
    src = open("main_app.py", encoding="utf-8").read()

    def test_no_se_guardan_en_la_sesion(self):
        i = self.src.index("def _playlist_session_state")
        j = self.src.index("def _write_playlist_session", i)
        self.assertIn("EVENT_ENTRY_ROLE", self.src[i:j])

    def test_sonar_marca_y_parar_limpia(self):
        self.assertIn("_played.setData(self.EVENT_PLAYED_ROLE, True)", self.src)
        i = self.src.index("def _stop_deck")
        self.assertIn("_drop_played_event_entry", self.src[i:i + 2500])


if __name__ == "__main__":
    unittest.main()


class EventosNoInsertan(unittest.TestCase):
    src = open("main_app.py", encoding="utf-8").read()

    def _fn(self):
        tree = ast.parse(self.src)
        node = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "play_instead_of_insert")
        ns = {"LEGACY_INSERT_ACTIONS": ("Insertar pista aleatoria", "Insertar rotación (.rot)")}
        exec(textwrap.dedent(ast.get_source_segment(self.src, node)), ns)
        return ns["play_instead_of_insert"]

    def test_aleatoria_suena_por_la_via_de_eventos(self):
        ev = {"name": "boletín", "action": "Insertar pista aleatoria", "param": "C:/carpeta", "immediate": False}
        out = self._fn()(ev)
        self.assertEqual(out["action"], "Reproducir Archivo de Audio...")
        self.assertEqual((out["param"], out["immediate"], out["name"]), ("C:/carpeta", False, "boletín"))
        self.assertEqual(ev["action"], "Insertar pista aleatoria")  # el evento guardado no cambia

    def test_rotacion_conserva_modo_y_posicion(self):
        ev = {"action": "Insertar rotación (.rot)", "param": "x.rot", "rot_mode": "Aleatoria", "rot_position": 3}
        out = self._fn()(ev)
        self.assertEqual((out["action"], out["rot_mode"], out["rot_position"]),
                         ("Reproducir Archivo de Audio...", "Aleatoria", 3))

    def test_otras_acciones_no_se_tocan(self):
        ev = {"action": "Reproducir Archivo de Audio...", "param": "a.mp3"}
        self.assertIs(self._fn()(ev), ev)

    def test_los_tres_ejecutores_lo_aplican(self):
        for name in ("_execute_scheduled_event", "_execute_immediate_event", "_execute_event_action"):
            i = self.src.index("    def %s(self, ev):\n" % name)
            self.assertIn("ev = play_instead_of_insert(ev)", self.src[i:i + 200])

    def test_ningun_evento_inserta_en_la_lista(self):
        self.assertFalse("add_track_path(entry, insert_row=row)\n                    if added" in self.src)
        self.assertFalse("EVENT_ENTRY_ROLE, True" in self.src)
        i = self.src.index("def _execute_event_action")
        j = self.src.index("def _show_build_info", i)
        self.assertFalse("add_track_path" in self.src[i:j])
        self.assertFalse("list_tracks.add" in self.src[i:j])


class EntradaQueFalla(unittest.TestCase):
    src = open("main_app.py", encoding="utf-8").read()

    def test_fallo_de_reproduccion_marca_la_entrada(self):
        self.assertEqual(self.src.count("self._mark_event_entry_played(curr_row)"), 2)
        tree = ast.parse(self.src)
        node = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_mark_event_entry_played")
        ns = {}
        exec(textwrap.dedent(ast.get_source_segment(self.src, node)), ns)
        item = FakeItem("ev", 1, 0)
        item.setData = lambda role, value: item.d.__setitem__(role, value)
        lw = SimpleNamespace(count=lambda: 1, item=lambda i: item)
        ns["_mark_event_entry_played"](SimpleNamespace(list_tracks=lw, EVENT_ENTRY_ROLE=ROLE, EVENT_PLAYED_ROLE=PLAYED), 0)
        self.assertTrue(item.d[PLAYED])


class RotationFromRandomFolderTests(unittest.TestCase):
    def _fn(self):
        src = open("main_app.py", encoding="utf-8").read()
        for node in ast.parse(src).body:
            if isinstance(node, ast.FunctionDef) and node.name == "rotation_tracks_from_entries":
                ns = {"os": __import__("os"), "RANDOM_PREFIX": "[ALEATORIA]",
                      "VALID_AUDIO_EXTENSIONS": {".mp3", ".wav", ".rot"}}
                exec(ast.get_source_segment(src, node), ns)
                return ns["rotation_tracks_from_entries"]
        raise AssertionError("falta rotation_tracks_from_entries")

    def test_random_folder_entry_is_kept_as_folder(self):
        import tempfile, os
        fn = self._fn()
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "a.mp3"); open(f, "w").close()
            tracks, invalid = fn(["[ALEATORIA]" + d, f, d])
            self.assertEqual(invalid, [])
            self.assertEqual(tracks, [os.path.abspath(d), os.path.abspath(f), os.path.abspath(d)])

    def test_missing_folder_and_rot_are_invalid(self):
        fn = self._fn()
        tracks, invalid = fn(["[ALEATORIA]/no/existe", "x.rot"])
        self.assertEqual(tracks, [])
        self.assertEqual(len(invalid), 2)

    def test_rot_resolves_folder_line_at_play(self):
        src = open("main_app.py", encoding="utf-8").read()
        self.assertIn("if os.path.isdir(resolved):\n                resolved = pick_random_audio_from_folder(resolved)", src)


class CatalogRemovedActionTests(unittest.TestCase):
    def test_eliminar_pista_not_in_catalog_but_kept_for_legacy(self):
        src = open("main_app.py", encoding="utf-8").read()
        a = src.index("combo_action.addItems([")
        block = src[a:src.index("])", a)]
        self.assertNotIn("Eliminar Pista Seleccionada", block)
        self.assertIn('"Eliminar Pista Seleccionada"):\n            combo_action.addItem(legacy_action)', src)
        self.assertIn('elif "Eliminar Pista" in action:', src)
