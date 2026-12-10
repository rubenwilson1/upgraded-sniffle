import re
import unittest


SRC = open("main_app.py", encoding="utf-8").read()
CPP = open("gui/srb_shell.cpp", encoding="utf-8").read()


class PerformanceProfileBufferTests(unittest.TestCase):
    """Valores de búfer que propone cada perfil de rendimiento (pedido de
    Rubén, dic 2026): bajo consumo 100 ms, equilibrado 50 ms, alto 25 ms.
    Siguen siendo valores por defecto ajustables a mano."""

    def test_perfiles_python(self):
        self.assertIn('{"low": 100, "balanced": 50, "high": 25}', SRC)

    def test_valores_anteriores_disponibles_en_el_combo(self):
        # 100 y 250 siguen pudiendo elegirse a mano en la UI Python.
        self.assertIn("(25, 50, 75, 100, 150, 250, 500, 1000, 2000)", SRC)

    def test_shell_cpp_mismos_valores(self):
        match = re.search(
            r'k == QStringLiteral\("low"\) \? (\d+) : k == QStringLiteral\("high"\) \? (\d+) : (\d+)',
            CPP)
        self.assertIsNotNone(match)
        self.assertEqual(match.groups(), ("100", "25", "50"))

    def test_shell_cpp_combo_incluye_25(self):
        self.assertIn("{25, 50, 75, 100, 150, 250, 500, 1000, 2000}", CPP)


if __name__ == "__main__":
    unittest.main()
