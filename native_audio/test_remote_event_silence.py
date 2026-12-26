import ast
import json
import os
from pathlib import Path
import time
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

import numpy as np

from native_cycle import KIND_PHYSICAL, NativeCycleDriver
from remote_audio import RemoteAudioRouter, effective_remote_silence, remote_event_silence
from remote_dialog import RemoteEventSilenceFields

# Keep the Windows desktop plugin: other fixtures in this discovery run
# exercise Win32 tray, HWND styles and the real global keyboard registration.
if os.name != "nt":
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QFormLayout, QDialog, QComboBox, QDoubleSpinBox

EVENT = dict(remote_silence_mode="on", remote_silence_db=-35, remote_silence_seconds=.3)


class RemoteEventSilenceTests(unittest.TestCase):
    def setUp(self):
        self.router = RemoteAudioRouter()
        for i in (0, 1):
            self.router.set_receiver_enabled(i, True)
            self.router.receivers[i].silence_enabled = True
        self.receiver = self.router.receivers[1]
        self.signal = np.full((100, 2), .01, dtype=np.float32)

    def test_planificador_writes_and_reopens_options(self):
        app = QApplication.instance() or QApplication([])
        dialog = QDialog()
        form = QFormLayout(dialog)
        controls = RemoteEventSilenceFields(form, {})
        self.assertEqual(controls.values(), {"remote_silence_mode": "inherit"})
        self.assertFalse(controls.seconds.isEnabled())
        controls.mode.setCurrentIndex(controls.mode.findData("on"))
        self.assertTrue(controls.seconds.isEnabled())
        controls.db.setValue(-35)
        controls.seconds.setValue(.3)
        loaded = RemoteEventSilenceFields(QFormLayout(), controls.values())
        self.assertEqual(loaded.values(), EVENT)
        controls.mode.setCurrentIndex(controls.mode.findData("off"))
        self.assertFalse(controls.db.isEnabled())
        self.assertFalse(remote_event_silence(controls.values())[0])
        controls.set_visible(False)
        self.assertFalse(form.isRowVisible(controls.mode))

    def test_real_event_editor_saves_and_reloads_selected_receiver_override(self):
        from main_app import RadioScheduler
        app = QApplication.instance() or QApplication([])
        fixture = dict(name="Recepción de ensayo", id="fixture", action="Activar recepción remota",
                       param="2", time="12:15:00", days=list(range(7)), category="General")
        saved = []
        scheduler = QDialog()
        scheduler.audio_engine = NS(scheduled_events=[fixture], event_categories=["General"],
                                    master_bus=NS(remote_audio=self.router))
        scheduler.category_filter = QComboBox()
        scheduler.category_filter.addItem("General")
        scheduler._refresh_list = lambda: None
        scheduler._get_parent_playlist = lambda: []
        expectations = [("inherit", 2), ("on", 2)]
        outer = self
        class Editor(QDialog):
            def exec(editor):
                outer.assertEqual(editor.windowTitle(), "Editar evento")
                combos = {item.accessibleName(): item for item in editor.findChildren(QComboBox)}
                spins = {item.accessibleName(): item for item in editor.findChildren(QDoubleSpinBox)}
                mode, slot = expectations.pop(0)
                choice = combos["Detector de silencio del receptor"]
                outer.assertEqual(choice.currentData(), mode)
                outer.assertEqual(combos["Recepción remota"].currentData(), str(slot))
                db = spins["Umbral de silencio del evento"]
                seconds = spins["Duración del silencio del evento"]
                if mode == "inherit":
                    choice.setCurrentIndex(choice.findData("on"))
                    db.setValue(-35)
                    seconds.setValue(.3)
                else:
                    outer.assertEqual((db.value(), seconds.value()), (-35, .3))
                return QDialog.Accepted
        with (patch("main_app.QDialog", Editor),
              patch("main_app.accessibility.speak_player"),
              patch("main_app.ConfigManager.save", side_effect=lambda engine, **kw:
                    saved.append(json.dumps(engine.scheduled_events)))):
            RadioScheduler._add_event_dialog(scheduler, 0)
            scheduler.audio_engine.scheduled_events = json.loads(saved[-1])
            RadioScheduler._add_event_dialog(scheduler, 0)
        self.assertFalse(expectations)
        self.assertEqual(remote_event_silence(json.loads(saved[-1])[0]), (True, -35, .3))

    def test_python_fallback_counts_signal_and_unavailable_audio(self):
        with patch("remote_audio.receiver_state", return_value=None):
            self.router.set_receiver_automatic(1, True, EVENT)
            self.assertFalse(self.router.detect_silence(1, self.signal, 1000))
            self.assertFalse(self.router.advance_missing_audio(1, 100, 1000))
            self.assertTrue(self.router.detect_silence(1, self.signal, 1000))
            self.assertFalse(self.router.detect_silence(0, self.signal, 1000))
            self.assertFalse(self.router.detect_silence(1, self.signal * 10, 1000))
            stored = self.router.export_config()["receivers"][1]
            self.assertEqual((stored["silence_enabled"], stored["silence_db"], stored["silence_seconds"]), (True, -55, 2))
            self.assertNotIn("event_silence", stored)
            self.router.set_receiver_automatic(1, True, {"remote_silence_mode": "off"})
            self.assertFalse(self.router.advance_missing_audio(1, 5000, 1000))
            self.router.set_receiver_automatic(1, False)
            self.assertEqual(effective_remote_silence(self.receiver), (True, -55, 2))
            self.assertFalse(self.router.advance_missing_audio(1, 100, 1000))

    def test_delayed_activation_uses_the_event_only_at_receiver_entry(self):
        tree = ast.parse((Path(__file__).resolve().parents[1] / "main_app.py").read_text(encoding="utf8"))
        fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_transition_remote_event")
        pending = []
        scope = dict(time=time, QTimer=NS(singleShot=lambda ms, cb: pending.append((ms, cb))))
        exec(compile(ast.Module(body=[fn], type_ignores=[]), "<transition>", "exec"), scope)
        class App:
            _transition_remote_event = scope["_transition_remote_event"]
            _retire_url_relay_for_receiver = lambda self: False
            _try_warm_remote_handoff = lambda self, *_: False
            audio_engine = NS(master_bus=NS(remote_audio=self.router))
            _set_automatic_remote = staticmethod(self.router.set_receiver_automatic)
        app = App()
        app._transition_remote_event(1, True, {**EVENT, "remote_previous_fade": .5})
        self.assertEqual(effective_remote_silence(self.receiver), (True, -55, 2))
        self.assertEqual(pending[0][0], 500)
        pending.pop()[1]()
        self.assertEqual(effective_remote_silence(self.receiver), (True, -35, .3))
        app._transition_remote_event(1, True, {"remote_silence_mode": "off"})
        self.assertFalse(effective_remote_silence(self.receiver)[0])
        app._transition_remote_event(1, False, {})
        self.assertEqual(effective_remote_silence(self.receiver), (True, -55, 2))

    def test_native_gates_only_programme_and_recovers_on_audible_input(self):
        drv = NativeCycleDriver.open(100, 1000)
        if drv is None:
            self.skipTest("sin biblioteca nativa")
        self.addCleanup(drv.close)
        self.receiver.monitor_destinations = {"preview"}
        drv.add_dest("master", KIND_PHYSICAL)
        drv.add_dest("preview", KIND_PHYSICAL, preview=True)
        mask = drv.mask_of(("master",))
        self.router.set_receiver_automatic(1, True, EVENT)
        drv.receiver_config(1, self.receiver, ("preview",))
        def feed(block):
            drv.receiver_receive(1, block)
            return drv.run(auto_mask=mask, slot_order=(1,))
        for _ in range(22):
            out = feed(self.signal)
        self.assertTrue(drv.receiver_state(1)[1])
        self.assertGreater(np.max(np.abs(out["preview"])), .005)
        self.assertEqual(np.max(np.abs(out["master"])), 0)
        for _ in range(22):
            out = feed(self.signal * 10)
        self.assertFalse(drv.receiver_state(1)[1])
        self.assertGreater(np.max(np.abs(out["master"])), .05)
        self.router.set_receiver_automatic(1, True, {"remote_silence_mode": "off"})
        drv.receiver_config(1, self.receiver, ("preview",))
        for _ in range(22):
            out = feed(self.signal)
        self.assertFalse(drv.receiver_state(1)[1])
        self.assertGreater(np.max(np.abs(out["master"])), .005)


if __name__ == "__main__":
    unittest.main()
