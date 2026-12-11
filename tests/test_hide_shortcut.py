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


@unittest.skipUnless(hide_shortcut._QT, "requiere PySide6")
class HotkeyEventTests(unittest.TestCase):
    def test_decodes_dispatcher_and_filters_id(self):
        import ctypes
        from unittest.mock import patch
        from PySide6.QtCore import QByteArray
        hotkey = hide_shortcut.GlobalHotkey()
        called = []
        hotkey.triggered.connect(lambda: called.append(1))
        msg = hide_shortcut._MSG()
        msg.message = hide_shortcut.WM_HOTKEY
        event_filter = hotkey.event_filter
        with patch.object(hide_shortcut.sys, "platform", "win32"):
            msg.wParam = 2
            self.assertEqual(event_filter.nativeEventFilter(QByteArray(b"windows_dispatcher_MSG"), ctypes.addressof(msg)), (False, 0))
            msg.wParam = 1041
            self.assertEqual(event_filter.nativeEventFilter(QByteArray(b"xcb_generic_event_t"), 0), (False, 0))
            self.assertEqual(event_filter.nativeEventFilter(QByteArray(b"windows_dispatcher_MSG"), ctypes.addressof(msg)), (True, 0))
        self.assertEqual(called, [1])


class ToggleLogicTests(unittest.TestCase):
    """El mismo atajo oculta cuando Broadcaster está al frente y lo muestra
    con foco en cualquier otro caso."""

    def _obj(self, visible, minimized, active):
        calls = []
        obj = SimpleNamespace(
            isVisible=lambda: visible, isMinimized=lambda: minimized,
            isActiveWindow=lambda: active,
            hide=lambda: calls.append("hide"),
            _show_from_hide=lambda: calls.append("show"),
            _tray_icon=SimpleNamespace(hide=lambda: calls.append("tray_hide")),
            _hidden_mode=False)
        g = {"accessibility": SimpleNamespace(speak_player=lambda *a, **k: None)}
        exec(extract("_toggle_hidden_mode"), g)
        return obj, calls, g["_toggle_hidden_mode"]

    def test_al_frente_oculta_ventana_y_bandeja(self):
        obj, calls, fn = self._obj(visible=True, minimized=False, active=True)
        fn(obj)
        self.assertEqual(calls, ["tray_hide", "hide"])
        self.assertTrue(obj._hidden_mode)

    def test_oculto_minimizado_o_sin_foco_muestra(self):
        for visible, minimized, active in ((False, False, False), (True, True, False),
                                           (True, False, False)):
            obj, calls, fn = self._obj(visible, minimized, active)
            fn(obj)
            self.assertEqual(calls, ["show"], (visible, minimized, active))
            self.assertFalse(obj._hidden_mode)

    def test_mostrar_reusa_la_restauracion_con_foco(self):
        g = {"accessibility": SimpleNamespace(speak_player=lambda *a, **k: None)}
        exec(extract("_show_from_hide"), g)
        calls = []
        obj = SimpleNamespace(_restore_from_tray=lambda: calls.append("restore"),
                              _hidden_mode=True)
        g["_show_from_hide"](obj)
        self.assertEqual(calls, ["restore"])
        self.assertFalse(obj._hidden_mode)


class WiringTests(unittest.TestCase):
    """Cableado: ajuste por defecto, guardado, canal de recuperación y
    coexistencia con el minimizado actual."""

    def _method(self, name):
        match = re.search(rf"\n    def {name}\(self[^\n]*\n(.*?)(?=\n    def |\nclass |\Z)",
                          SRC, re.S)
        self.assertIsNotNone(match, name)
        return match.group(1)

    def test_atajo_fijo_ignora_perfiles_antiguos(self):
        self.assertEqual(hide_shortcut.FIXED_HIDE_SHORTCUT, "Ctrl+Shift+H")
        self.assertNotIn("system_hide_shortcut", SRC)
        self.assertIn('system_settings.pop("hide_shortcut", None)', SRC)
        calls = []
        obj = SimpleNamespace(_global_hotkey=SimpleNamespace(
            configure=lambda hwnd, shortcut: calls.append((hwnd, shortcut)) or True),
            audio_engine=SimpleNamespace(system_settings={"hide_shortcut": ""}))
        g = {"FIXED_HIDE_SHORTCUT": hide_shortcut.FIXED_HIDE_SHORTCUT}
        exec(extract("_refresh_hide_shortcut"), g)
        g["_refresh_hide_shortcut"](obj)
        self.assertEqual(calls, [(0, "Ctrl+Shift+H")])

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

    def test_minimizado_actual_intacto(self):
        body = self._method("changeEvent")
        self.assertIn("_hide_minimized_to_tray", body)
        body = self._method("_restore_from_tray")
        self.assertIn("showNormal()", body)


if __name__ == "__main__":
    unittest.main()
