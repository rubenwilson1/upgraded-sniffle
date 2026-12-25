"""Entradas: atajos por zona, ranuras de tonos y controles Qt."""
import ast
import importlib.util
import os
from pathlib import Path
import re
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
SRC = (ROOT / "main_app.py").read_text(encoding="utf-8")


def load_helpers():
    tree = ast.parse(SRC)
    wanted = {"INPUT_COUNT", "_INPUT_BANK_SHORTCUTS", "_URL_TONE_SLOT", "input_shortcut",
              "line_tone_slot", "line_for_tone_slot", "input_tone_slot"}
    nodes = []
    for node in tree.body:
        names = set()
        if isinstance(node, ast.Assign):
            names = {t.id for t in node.targets if isinstance(t, ast.Name)}
        elif isinstance(node, ast.FunctionDef):
            names = {node.name}
        if names & wanted:
            nodes.append(node)
    scope = {}
    exec(compile(ast.Module(nodes, []), "main_app_helpers", "exec"), scope)
    return scope


class InputCountTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.h = load_helpers()

    def test_ten_keys_per_bank_and_no_static_duplicates(self):
        self.assertEqual(self.h["INPUT_COUNT"], 10)
        bank = self.h["_INPUT_BANK_SHORTCUTS"]
        self.assertEqual(bank, {"mic": "Alt+PgUp", "line": "Alt+PgDown"})
        shortcut = self.h["input_shortcut"]
        keys = [shortcut(i) for i in range(1, 11)]
        self.assertEqual(keys, [f"Ctrl+Shift+{d}" for d in "1234567890"])
        for key in keys + list(bank.values()):
            self.assertLessEqual(SRC.count('"' + key + '"'), 1, key)
        self.assertNotRegex(SRC, re.compile(r"min\([23], int\((?:ev|old)\.get\(\"(?:connection|tone)_line"))

    def test_tone_slots_stay_stable_and_are_bijective(self):
        slot, back, by_source = (self.h[k] for k in ("line_tone_slot", "line_for_tone_slot", "input_tone_slot"))
        self.assertEqual([slot(i) for i in range(1, 11)], [10, 11, 12, 14, 15, 16, 17, 18, 19, 20])
        self.assertEqual([by_source("remote", i) for i in range(1, 11)], list(range(10)))
        self.assertEqual(by_source("url", 1), 13)
        self.assertEqual(back(13), 0)
        for number in range(1, 11):
            self.assertEqual(by_source("line", number), slot(number))
            self.assertEqual(back(slot(number)), number)
        for invalid in (0, 11, 20):
            self.assertEqual(by_source("remote", invalid), -1)
            self.assertEqual(by_source("line", invalid), -1)
        self.assertEqual(back(21), 0)
        self.assertEqual(by_source("unexpected", 1), -1)

    @unittest.skipUnless(sys.platform == "win32" and os.environ.get("GITHUB_ACTIONS") == "true"
                         and importlib.util.find_spec("PySide6") is not None, "Disposable Windows CI with Qt only")
    def test_qt_dispatch_and_legacy_profile(self):
        process = subprocess.run([sys.executable, "-u", str(ROOT / "packaging/diagnostics/entradas-zonas-qt.py")],
                                 cwd=ROOT, env=dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONUTF8="1"),
                                 encoding="utf-8", errors="replace", capture_output=True, timeout=35)
        print(process.stdout, end="")
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        self.assertIn("PASS entradas Qt 10+10", process.stdout)


if __name__ == "__main__":
    unittest.main()
