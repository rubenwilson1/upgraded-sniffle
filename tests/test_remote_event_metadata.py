import ast
import re
import unittest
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


def method_body(name):
    match = re.search(rf"\n    def {name}\(self[^\n]*\n(.*?)(?=\n    def |\nclass |\Z)",
                      SRC, re.S)
    assert match, name
    return match.group(1)


class RemoteEventMetadataTests(unittest.TestCase):
    """Al activar/desactivar un receptor desde un evento, el nombre del evento
    llega a los metadatos del encoder si la casilla está marcada (Rubén, dic
    2026): antes el encoder conservaba el título anterior."""

    def test_rama_recepcion_envia_metadatos(self):
        body = method_body("_execute_event_action")
        start = body.index('if action in ("Activar recepción remota"')
        end = body.index("return", start)
        branch = body[start:end]
        self.assertIn("self._send_event_metadata(ev)", branch)

    def test_send_event_metadata_respeta_la_casilla(self):
        sent = []
        g = {"encoder_manager": SimpleNamespace(
            update_music_metadata=lambda title: sent.append(title))}
        exec(extract("_send_event_metadata"), g)
        fn = g["_send_event_metadata"]
        fn(SimpleNamespace(), {"event_metadata": True, "name": "Conexión con la red"})
        fn(SimpleNamespace(), {"event_metadata": False, "name": "Otro"})
        fn(SimpleNamespace(), {"event_metadata": True})
        self.assertEqual(sent, ["Conexión con la red", "Evento"])

    def test_no_toca_audio(self):
        # La rama de recepción no corta ni detiene nada: solo metadatos.
        body = method_body("_execute_event_action")
        start = body.index('if action in ("Activar recepción remota"')
        end = body.index("return", start)
        branch = body[start:end]
        self.assertNotIn("stop_principal", branch)
        self.assertNotIn("local_break", branch)


if __name__ == "__main__":
    unittest.main()
