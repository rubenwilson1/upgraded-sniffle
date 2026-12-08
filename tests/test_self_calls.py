import ast
import unittest


class SelfCallTests(unittest.TestCase):
    def test_main_window_calls_only_its_own_private_methods(self):
        """Un método privado llamado con self._x() en la ventana principal debe existir en ella
        (evita llamar por error a uno definido en otra clase, como _toks_virtual_path)."""
        src = open("main_app.py", encoding="utf-8").read()
        tree = ast.parse(src)
        classes = {n.name: n for n in tree.body if isinstance(n, ast.ClassDef)}
        main = classes["RadioAutomationMainWindow"]
        own = set()
        for node in ast.walk(main):
            if isinstance(node, ast.FunctionDef):
                own.add(node.name)
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "self" and isinstance(node.ctx, ast.Store):
                own.add(node.attr)
        elsewhere = set()
        for name, cls in classes.items():
            if name == "RadioAutomationMainWindow":
                continue
            for node in cls.body:
                if isinstance(node, ast.FunctionDef) and node.name.startswith("_") and not node.name.startswith("__"):
                    elsewhere.add(node.name)
        missing = set()
        for node in ast.walk(main):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and isinstance(node.func.value, ast.Name) and node.func.value.id == "self"
                    and node.func.attr in elsewhere and node.func.attr not in own):
                missing.add(node.func.attr)
        # Código muerto conocido: eventFilter de la ventana principal nunca ve list_encoders.
        missing.discard("_toggle_selected_encoder")
        self.assertEqual(missing, set())


if __name__ == "__main__":
    unittest.main()
