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
    def test_recovery_restores_same_window(self):
        calls = []
        g = {"accessibility": SimpleNamespace(speak_player=lambda *a, **k: calls.append('announce')),
             "QTimer": SimpleNamespace(singleShot=lambda ms, callback: callback()),
             "QApplication": SimpleNamespace(instance=lambda: SimpleNamespace(setQuitOnLastWindowClosed=lambda enabled: None))}
        exec(extract("_show_from_hide"), g)
        g['_show_from_hide'](SimpleNamespace(showNormal=lambda: calls.append('restore'), raise_=lambda: None,
                                            activateWindow=lambda: None, _focus_principal_list=lambda: None))
        self.assertEqual(calls, ['restore', 'announce'])


class WiringTests(unittest.TestCase):
    """Atajo a la bandeja y cierre normal separados."""

    def _method(self, name):
        match = re.search(rf"\n    def {name}\(self[^\n]*\n(.*?)(?=\n    def |\nclass |\Z)",
                          SRC, re.S)
        self.assertIsNotNone(match, name)
        return match.group(1)

    def test_local_shortcuts_are_separate_and_old_global_is_not_registered(self):
        tray, exit_app = object(), object()
        window = SimpleNamespace(_minimize_main_window=tray, _exit_application=exit_app)
        window_context = object()

        class Shortcut:
            def __init__(self, key, parent):
                self.key, self.parent = key, parent
                self.activated = SimpleNamespace(connect=lambda target: setattr(self, 'target', target))

            def setContext(self, value):
                self.context = value

            def setAutoRepeat(self, value):
                self.repeat = value

        env = dict(QShortcut=Shortcut, QKeySequence=lambda value: value,
                   Qt=SimpleNamespace(WindowShortcut=window_context))
        exec(extract('_setup_window_shortcuts'), env)
        env['_setup_window_shortcuts'](window)
        self.assertEqual([(s.key, s.target, s.context, s.repeat, s.parent) for s in window._window_shortcuts],
                         [('Alt+F4', tray, window_context, False, window),
                          ('Ctrl+Alt+F4', exit_app, window_context, False, window)])
        self.assertIn("self._show_minimized_tray_icon()", self._method("_minimize_main_window"))
        self.assertIn("self.showMinimized()", self._method("_minimize_main_window"))
        self.assertNotIn("GlobalHotkey", SRC)
        self.assertNotIn("system_hide_shortcut", SRC)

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

    def test_profiles_previous_and_current_keep_startup_preference_without_tray_settings(self):
        tree = ast.parse(SRC)
        fn = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == '_load_system_settings')
        env = {}
        exec(compile(ast.Module(body=[fn], type_ignores=[]), '<migration>', 'exec'), env)
        for stored, startup in [({}, False), ({'start_hidden': True}, True), ({'start_hidden': False}, False),
                                ({'start_minimized': True, 'tray': True, 'tray_on_close': True}, True),
                                ({'start_minimized': False, 'start_hidden': True}, False)]:
            stored = {**stored, 'playlist_autoplay': True, 'development_updates': True}
            before = dict(stored)
            merged = env['_load_system_settings']({'start_minimized': False, 'seek_seconds': 5}, stored)
            self.assertEqual(merged, dict(start_minimized=startup, seek_seconds=5, playlist_autoplay=True, development_updates=True))
            self.assertEqual(stored, before)
        self.assertNotIn("system_tray_on_close", SRC)
        self.assertNotIn("system_tray_enabled", SRC)
        self.assertNotIn("system_settings", self._method("_show_minimized_tray_icon"))
        self.assertNotIn("setWindowFlag(Qt.WindowMinimizeButtonHint, False)", SRC)

    def test_inicio_minimizado_con_o_sin_recuperacion_local(self):
        for preference in (True, False):
            calls = []
            g = {"Qt": SimpleNamespace(OtherFocusReason=0), "sys": SimpleNamespace(platform="win32"),
                 "logging": SimpleNamespace(getLogger=lambda name: SimpleNamespace(warning=lambda *a, **k: None)),
                 "QTimer": SimpleNamespace(singleShot=lambda ms, fn: calls.append(("timer", ms)))}
            exec(extract("_show_at_startup"), g)
            obj = SimpleNamespace(audio_engine=SimpleNamespace(system_settings={"start_minimized": preference}),
                                  showMinimized=lambda: calls.append("minimize"), _ensure_windows_start_minimized=lambda: calls.append("verify"),
                                  _reassert_startup_minimized=lambda: None, _startup_to_tray=lambda: False,
                                  show=lambda: calls.append("show"), activateWindow=lambda: calls.append("activate"),
                                  deck_principal_list=SimpleNamespace(setFocus=lambda reason: calls.append("focus")))
            g["_show_at_startup"](obj)
            self.assertEqual(calls, ["minimize", "verify", ("timer", 4000), ("timer", 12000), ("timer", 30000)] if preference else ["show", "activate", "focus"])

    def test_inicio_minimizado_va_a_la_bandeja_si_esta_disponible(self):
        calls = []
        g = {"Qt": SimpleNamespace(OtherFocusReason=0), "sys": SimpleNamespace(platform="win32"),
             "logging": SimpleNamespace(getLogger=lambda name: SimpleNamespace(warning=lambda *a, **k: None)),
             "QTimer": SimpleNamespace(singleShot=lambda ms, fn: calls.append(("timer", ms)))}
        exec(extract("_show_at_startup"), g)
        obj = SimpleNamespace(audio_engine=SimpleNamespace(system_settings={"start_minimized": True}),
                              showMinimized=lambda: calls.append("minimize"), _ensure_windows_start_minimized=lambda: calls.append("verify"),
                              _reassert_startup_minimized=lambda: None, _startup_to_tray=lambda: calls.append("tray") or True)
        g["_show_at_startup"](obj)
        self.assertEqual(calls, ["tray", ("timer", 4000), ("timer", 12000), ("timer", 30000)])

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
