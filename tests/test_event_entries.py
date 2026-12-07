import unittest
from types import SimpleNamespace
import ast
import textwrap

ROLE = 1000 + 31


def _load():
    src = open("main_app.py", encoding="utf-8").read()
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "_drop_played_event_entry":
            code = textwrap.dedent(ast.get_source_segment(src, node))
            ns = {}
            exec(code, ns)
            return ns["_drop_played_event_entry"]
    raise AssertionError("falta _drop_played_event_entry")


drop = _load()


class FakeItem:
    def __init__(self, flag=False):
        self.flag = flag
    def data(self, role):
        return self.flag if role == ROLE else None


class FakeList:
    def __init__(self, flags):
        self.items = [FakeItem(f) for f in flags]
        self.cur = 0
    def item(self, i):
        return self.items[i]
    def takeItem(self, i):
        return self.items.pop(i)
    def setCurrentRow(self, i):
        self.cur = i


class EntradasDeEvento(unittest.TestCase):
    def _run(self, flags, playing):
        w = SimpleNamespace(list_tracks=FakeList(flags), _playing_row=playing,
                            EVENT_ENTRY_ROLE=ROLE)
        count, row = drop(w, len(flags), playing)
        return w, count, row

    def test_entrada_de_evento_sonada_se_quita(self):
        w, count, row = self._run([False, True, False], 1)
        self.assertEqual((count, row, len(w.list_tracks.items)), (2, 0, 2))
        self.assertEqual((row + 1) % count, 1)  # la siguiente es la que estaba detras

    def test_primera_fila_da_la_vuelta(self):
        w, count, row = self._run([True, False, False], 0)
        self.assertEqual((row + 1) % count, 0)

    def test_pista_normal_se_queda(self):
        w, count, row = self._run([False, False], 0)
        self.assertEqual((count, row), (2, 0))

    def test_entrada_no_sonada_no_se_quita(self):
        w, count, row = self._run([False, True], -1)
        self.assertEqual(count, 2)


if __name__ == "__main__":
    unittest.main()
