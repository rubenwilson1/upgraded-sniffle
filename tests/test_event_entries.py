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

    def test_insercion_marca_la_entrada(self):
        self.assertIn("added.setData(self.EVENT_ENTRY_ROLE, True)", self.src)

    def test_sonar_marca_y_parar_limpia(self):
        self.assertIn("_played.setData(self.EVENT_PLAYED_ROLE, True)", self.src)
        i = self.src.index("def _stop_deck")
        self.assertIn("_drop_played_event_entry", self.src[i:i + 2500])


if __name__ == "__main__":
    unittest.main()


class InsertarYArrancar(unittest.TestCase):
    src = open("main_app.py", encoding="utf-8").read()

    def _row(self, playing, current, count):
        tree = ast.parse(self.src)
        node = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_event_insert_row")
        ns = {}
        exec(textwrap.dedent(ast.get_source_segment(self.src, node)), ns)
        lw = SimpleNamespace(count=lambda: count, currentRow=lambda: current)
        return ns["_event_insert_row"](SimpleNamespace(list_tracks=lw, _playing_row=playing))

    def test_suena_pista_va_detras(self):
        self.assertEqual(self._row(2, 2, 5), 3)

    def test_sin_pista_sonando_va_detras_de_la_ultima(self):
        # tras la locucion horaria: la siguiente que se reproduce es la insertada
        self.assertEqual(self._row(-1, 2, 5), 3)

    def test_sin_seleccion_va_al_final(self):
        self.assertEqual(self._row(-1, -1, 5), 5)

    def test_tras_insertar_arranca_la_siguiente(self):
        i = self.src.index("elif inserted_entry and not self._programme_track_busy():")
        self.assertIn("self._next_track_deck(1, auto_advance=True)", self.src[i:i + 900])
        self.assertIn("inserted_entry = False", self.src[i - 8000:i])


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
