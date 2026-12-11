import ast
import re
import unittest
from types import SimpleNamespace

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


class ToggleLogicTests(unittest.TestCase):
    """El mismo atajo oculta cuando Broadcaster está al frente y lo muestra
    con foco en cualquier otro caso."""

    def _obj(self, visible, minimized, active):
        calls = []
        obj = SimpleNamespace(
            isVisible=lambda: visible, isMinimized=lambda: minimized,
            isActiveWindow=lambda: active,
            hide=lambda: calls.append("hide"),
            _show_from_hide=lambda: calls.append("show"))
        g = {"accessibility": SimpleNamespace(speak_player=lambda *a, **k: None)}
        exec(extract("_toggle_hidden_mode"), g)
        return obj, calls, g["_toggle_hidden_mode"]

    def test_al_frente_oculta_sin_cerrar(self):
        obj, calls, fn = self._obj(visible=True, minimized=False, active=True)
        fn(obj)
        self.assertEqual(calls, ["hide"])

    def test_oculto_minimizado_o_sin_foco_muestra(self):
        for visible, minimized, active in ((False, False, False), (True, True, False),
                                           (True, False, False)):
            obj, calls, fn = self._obj(visible, minimized, active)
            fn(obj)
            self.assertEqual(calls, ["show"], (visible, minimized, active))

    def test_mostrar_reusa_la_restauracion_con_foco(self):
        calls = []
        g = {"accessibility": SimpleNamespace(speak_player=lambda *a, **k: None),
             "QTimer": SimpleNamespace(singleShot=lambda ms, callback: callback()),
             "QApplication": SimpleNamespace(instance=lambda: SimpleNamespace(
                 setQuitOnLastWindowClosed=lambda enabled: calls.append(("quit", enabled))))}
        exec(extract("_show_from_hide"), g)
        obj = SimpleNamespace(showNormal=lambda: calls.append("show"),
                              raise_=lambda: calls.append("raise"),
                              activateWindow=lambda: calls.append("activate"),
                              _focus_principal_list=lambda: calls.append("focus"))
        g["_show_from_hide"](obj)
        self.assertEqual(calls, ["show", ("quit", True), "raise", "activate", "focus"])


class WiringTests(unittest.TestCase):
    """Atajo fijo y cierre sin bandeja."""

    def _method(self, name):
        match = re.search(rf"\n    def {name}\(self[^\n]*\n(.*?)(?=\n    def |\nclass |\Z)",
                          SRC, re.S)
        self.assertIsNotNone(match, name)
        return match.group(1)

    def test_atajo_fijo_ignora_perfiles_antiguos(self):
        self.assertEqual(hide_shortcut.FIXED_HIDE_SHORTCUT, "Ctrl+Shift+H")
        self.assertNotIn("system_hide_shortcut", SRC)
        self.assertIn('("hide_shortcut", "start_minimized", "tray", "tray_on_close")', SRC)
        calls = []
        obj = SimpleNamespace(_global_hotkey=SimpleNamespace(
            receiver_handle=lambda: 1234,
            configure=lambda hwnd, shortcut: calls.append((hwnd, shortcut)) or True),
            audio_engine=SimpleNamespace(system_settings={"hide_shortcut": ""}))
        g = {"FIXED_HIDE_SHORTCUT": hide_shortcut.FIXED_HIDE_SHORTCUT,
             "sys": SimpleNamespace(platform="win32")}
        exec(extract("_refresh_hide_shortcut"), g)
        g["_refresh_hide_shortcut"](obj)
        self.assertEqual(calls, [(1234, "Ctrl+Shift+H")])

    def test_registro_al_arrancar(self):
        self.assertIn("self._setup_hide_shortcut()", SRC)
        self.assertIn("app.aboutToQuit.connect(self._global_hotkey.shutdown)", SRC)

    def test_recuperacion_al_abrir_el_icono(self):
        main_idx = SRC.index('if __name__ == "__main__":')
        main_block = SRC[main_idx:]
        self.assertIn("QLocalSocket", main_block)
        self.assertIn("show_server_name(DATA_DIR)", main_block)
        # El aviso de perfil en uso sigue como respaldo.
        self.assertIn("Perfil en uso", main_block)

    def test_minimizado_antiguo_eliminado(self):
        for name in ("QSystemTrayIcon", "showMinimized(", "_tray_icon", "_restore_from_tray",
                     "system_close_action", "system_tray", "system_start_minimized"):
            self.assertNotIn(name, SRC)
        self.assertIn("setWindowFlag(Qt.WindowMinimizeButtonHint, False)", SRC)
        self.assertIn("Iniciar automáticamente con Windows", SRC)

    def test_inicio_oculto_solo_si_las_dos_formas_de_volver_estan_listas(self):
        for preference, hotkey, recovery in ((True, True, True), (True, False, True),
                (True, True, False), (False, True, True)):
            calls = []
            app = SimpleNamespace(setQuitOnLastWindowClosed=lambda v: calls.append(("quit", v)))
            g = {"QApplication": SimpleNamespace(instance=lambda: app),
                 "Qt": SimpleNamespace(OtherFocusReason=0)}
            exec(extract("_show_at_startup"), g)
            obj = SimpleNamespace(audio_engine=SimpleNamespace(system_settings={
                "start_hidden": preference, "start_minimized": True}),
                _hide_shortcut_ready=hotkey, _show_server=object() if recovery else None,
                show=lambda: calls.append("show"), activateWindow=lambda: calls.append("activate"),
                deck_principal_list=SimpleNamespace(setFocus=lambda reason: calls.append("focus")))
            g["_show_at_startup"](obj)
            expected = [("quit", False)] if preference and hotkey and recovery else ["show", "activate", "focus"]
            self.assertEqual(calls, expected)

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
