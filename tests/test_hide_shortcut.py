import ast
import re
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import hide_shortcut


SRC = open("main_app.py", encoding="utf-8").read()


def extract(name):
    tree = ast.parse(SRC)
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            for item in node.body:
                if isinstance(item, ast.FunctionDef) and item.name == name:
                    return compile(ast.Module(body=[item], type_ignores=[]), "<x>", "exec")
    raise AssertionError(name)


class ParseShortcutTests(unittest.TestCase):
    """Ctrl+Mayús+H y variantes se traducen a modificadores y tecla Win32."""

    def test_ctrl_shift_h(self):
        self.assertEqual(hide_shortcut.parse_shortcut("Ctrl+Shift+H"),
                         (hide_shortcut._MODS["ctrl"] | hide_shortcut._MODS["shift"], ord("H")))

    def test_modificadores_en_cualquier_orden_y_mayusculas(self):
        mods, vk = hide_shortcut.parse_shortcut("shift+ctrl+h")
        self.assertEqual(vk, ord("H"))
        self.assertEqual(mods, hide_shortcut._MODS["ctrl"] | hide_shortcut._MODS["shift"])

    def test_teclas_de_funcion_y_dígitos(self):
        self.assertEqual(hide_shortcut.parse_shortcut("Ctrl+Alt+F9"),
                         (hide_shortcut._MODS["ctrl"] | hide_shortcut._MODS["alt"], 0x78))
        self.assertEqual(hide_shortcut.parse_shortcut("Ctrl+Shift+5"),
                         (hide_shortcut._MODS["ctrl"] | hide_shortcut._MODS["shift"], ord("5")))

    def test_rechaza_lo_no_registrable(self):
        for bad in ("", None, "H", "Ctrl+", "Ctrl+Shift", "Ctrl+¿", "Ctrl+H+M"):
            self.assertIsNone(hide_shortcut.parse_shortcut(bad), bad)


class RegisterGuardTests(unittest.TestCase):
    """Fuera de Windows no registra nada y no rompe."""

    def test_register_fuera_de_windows_es_falso(self):
        import sys
        if sys.platform == "win32":
            self.skipTest("solo fuera de Windows")
        self.assertFalse(hide_shortcut.register_hotkey(0, 0x6, ord("H")))
        hide_shortcut.unregister_hotkey(0)

    def test_configure_fuera_de_windows_es_falso(self):
        import sys
        if sys.platform == "win32":
            self.skipTest("solo fuera de Windows")
        hotkey = hide_shortcut.GlobalHotkey()
        self.assertFalse(hotkey.configure(1234, "Ctrl+Shift+H"))


class HideLogicTests(unittest.TestCase):
    def test_restore_uses_old_tray_path(self):
        calls = []
        g = {"accessibility": SimpleNamespace(speak_player=lambda *a, **k: calls.append('announce'))}
        exec(extract("_show_from_hide"), g)
        g['_show_from_hide'](SimpleNamespace(_restore_from_tray=lambda: calls.append('restore')))
        self.assertEqual(calls, ['restore', 'announce'])


class WiringTests(unittest.TestCase):
    """Atajo fijo y cierre sin bandeja."""

    def _method(self, name):
        match = re.search(rf"\n    def {name}\(self[^\n]*\n(.*?)(?=\n    def |\nclass |\Z)",
                          SRC, re.S)
        self.assertIsNotNone(match, name)
        return match.group(1)

    def test_local_shortcuts_are_separate_and_old_global_is_not_registered(self):
        body = self._method("_setup_window_actions")
        self.assertNotIn('"Alt+F4"', body)
        self.assertIn("self.showMinimized", body)
        self.assertIn('"Ctrl+Alt+F4", self._exit_application', body)
        self.assertIn("Qt.WindowShortcut", body)
        self.assertIn("setAutoRepeat(False)", body)
        self.assertNotIn("GlobalHotkey", SRC)
        self.assertNotIn("system_hide_shortcut", SRC)
        self.assertIn('("hide_shortcut", "start_hidden")', SRC)

    def test_identidad_del_canal_windows_no_depende_de_barras_y_mayusculas(self):
        root = "C:/Users/Fixture/AppData/Local/ServiciosRadioBroadcaster"
        with patch.object(hide_shortcut.sys, "platform", "win32"):
            canonical = hide_shortcut.show_server_name(root + "/principal")
            variant = hide_shortcut.show_server_name(root.swapcase().replace("/", chr(92)) + chr(92) + "PRINCIPAL/.")
            self.assertEqual(canonical, variant)
            self.assertNotEqual(canonical, hide_shortcut.show_server_name(root + "/perfiles/pruebas"))

    def test_recuperacion_al_abrir_el_icono(self):
        main_block = SRC[SRC.index('if __name__ == "__main__":'):]
        self.assertIn("request_show_existing(DATA_DIR)", main_block)
        self.assertIn("Perfil en uso", main_block)

    def test_minimizado_antiguo_restaura_opciones_sin_atajo_de_ocultacion(self):
        for name in ("QSystemTrayIcon", "showMinimized(", "_tray_icon", "_restore_from_tray",
                     "system_close_action", "system_tray", "system_start_minimized"):
            self.assertIn(name, SRC)
        self.assertNotIn("setWindowFlag(Qt.WindowMinimizeButtonHint, False)", SRC)
        self.assertNotIn("def _hide_main_window", SRC)

    def test_inicio_minimizado_con_o_sin_recuperacion_local(self):
        for preference in (True, False):
            calls = []
            g = {}
            exec(extract("_show_at_startup"), g)
            obj = SimpleNamespace(audio_engine=SimpleNamespace(system_settings={"start_minimized": preference}),
                                  showMinimized=lambda: calls.append("minimize"),
                                  show=lambda: calls.append("show"), activateWindow=lambda: calls.append("activate"),
                                  _focus_principal_list=lambda: calls.append("focus"))
            g["_show_at_startup"](obj)
            self.assertEqual(calls, ["minimize"] if preference else ["show", "activate", "focus"])

    def test_cierre_guarda_y_conserva_salida_real(self):
        body = self._method("closeEvent")
        self.assertIn("_save_playlist_session(sync=True)", body)
        self.assertIn("encoder_manager.save()", body)
        self.assertIn("self.audio_engine.shutdown()", body)
        self.assertIn("QApplication.instance().quit()", body)
        self.assertNotIn("self.hide()", body)
        self.assertIn("self.close()", self._method("_exit_application"))


if __name__ == "__main__":
    unittest.main()
