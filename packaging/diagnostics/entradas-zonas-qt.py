"""Teclado, indicador, menú y perfiles de las entradas sin capturar dispositivos reales."""
import json
import logging
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit

root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root))
with tempfile.TemporaryDirectory(prefix="srb-entradas-qt-", ignore_cleanup_errors=True) as tmp:
    os.environ.update(LOCALAPPDATA=tmp, APPDATA=tmp, SRB_MAIN_DATA_DIR=tmp)
    sys.argv[:] = [sys.argv[0], "--profile", "EntradasLab"]
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager, "_init_speech", lambda _: None):
        import main_app as product
    product.NativeCycleDriver = product.NativeEngine = product.NativeRemoteMix = None
    product.NativeBusQueue.open = classmethod(lambda cls, *args: None)
    for name in ("_startup_services", "_start_configured_remote_server", "_start_remote_services", "_check_updates"):
        setattr(product.RadioAutomationMainWindow, name, lambda *_: None)
    product.sd.query_devices = lambda *_, **__: []
    speech, other_shortcuts = [], []
    product.RadioAutomationMainWindow._play_sintonia = lambda _, i: other_shortcuts.append(("sintonía", i))
    product.RadioAutomationMainWindow._play_pisador = lambda _, i: other_shortcuts.append(("pisador", i))
    product.RadioAutomationMainWindow._seek_deck_from_key = lambda _, deck, direction: other_shortcuts.append((deck, direction))
    product.accessibility.speak_player = lambda text, **_: speech.append(text)
    app = QApplication([])
    window = product.RadioAutomationMainWindow()
    engine = window.audio_engine
    for name in ("clock_timer", "_presenter_timer", "_tone_timer", "_ddns_timer", "relay_title_timer", "_update_timer", "_duration_refresh_timer"):
        getattr(window, name).stop()
    engine.time_announcement_enabled = False
    real_streams = engine.mic_streams, engine.line_streams
    operations = []

    def simulated(kind, number):
        stream = SimpleNamespace(is_active=False)
        def start(*_):
            stream.is_active = True
            operations.append((kind, number, True))
        def stop():
            stream.is_active = False
            operations.append((kind, number, False))
        stream.start, stream.stop = start, stop
        return stream

    engine.mic_streams = {i: simulated("mic", i) for i in range(1, 11)}
    engine.line_streams = {i: simulated("line", i) for i in range(1, 11)}
    focus = window.deck_principal_list
    numbers = (Qt.Key_1, Qt.Key_2, Qt.Key_3, Qt.Key_4, Qt.Key_5, Qt.Key_6, Qt.Key_7, Qt.Key_8, Qt.Key_9, Qt.Key_0)
    mods = Qt.ControlModifier | Qt.ShiftModifier
    try:
        assert all(set(d) == set(range(1, 11)) for d in real_streams + (engine.dsp.mic_processors, engine.dsp.line_processors))
        window.resize(1280, 760)
        window.show()
        app.setActiveWindow(window)
        focus.setFocus()
        app.processEvents()
        assert window._input_bank == "mic" and window._input_bank_label.text() == "Zona de micrófonos"
        assert len(window._input_mouse_buttons) == 20 and not operations
        tools = next(a.menu() for a in window.menuBar().actions() if a.text() == "&Herramientas")
        labels = {a.text() for a in tools.actions()}
        assert labels.isdisjoint({"Zona de entradas", "Lanzar programa enlatado en cola", "Ejecutar un pase enlatado por fecha…"}), labels
        for key in numbers:
            QTest.keyClick(focus, key, mods)
        assert operations == [("mic", n, True) for n in range(1, 11)], operations
        before_switch = operations.copy()
        QTest.keyClick(focus, Qt.Key_PageDown, Qt.AltModifier)
        assert operations == before_switch and window._input_bank == "line"
        assert window._input_bank_label.isVisible() and window._input_bank_label.accessibleName() == "Zona de líneas"
        assert speech[-1] == "Zona de líneas"
        for key in numbers:
            QTest.keyClick(focus, key, mods)
        assert operations[10:] == [("line", n, True) for n in range(1, 11)], operations
        assert all(stream.is_active for stream in engine.mic_streams.values())
        assert all(stream.is_active for stream in engine.line_streams.values())
        QTest.keyClick(focus, Qt.Key_PageUp, Qt.ControlModifier)
        QTest.keyClick(focus, Qt.Key_PageDown, Qt.ControlModifier)
        QTest.keyClick(focus, Qt.Key_0, Qt.ControlModifier)
        QTest.keyClick(focus, Qt.Key_0)
        assert other_shortcuts == [("Principal", -1), ("Principal", 1), ("sintonía", 9), ("pisador", 9)], other_shortcuts
        assert window._input_bank == "line" and len(operations) == 20
        QTest.keyClick(focus, Qt.Key_PageUp, Qt.AltModifier)
        assert window._input_bank == "mic" and len(operations) == 20 and speech[-1] == "Zona de micrófonos"
        QTest.keyClick(focus, Qt.Key_PageDown, Qt.AltModifier)
        assert window._input_bank == "line" and len(operations) == 20
        QTest.keyClick(focus, Qt.Key_0, mods)
        assert operations[-1] == ("line", 10, False) and engine.mic_streams[10].is_active
        button = next(b for kind, number, b in window._input_mouse_buttons if kind == "mic" and number == 10)
        QTest.mouseClick(button, Qt.LeftButton)
        assert operations[-1] == ("mic", 10, False) and window._input_bank == "line"
        temp_input = QLineEdit(window)
        temp_input.show()
        temp_input.setFocus()
        app.processEvents()
        assert app.focusWidget() is temp_input
        QTest.keyClick(temp_input, Qt.Key_0, mods)
        QTest.keyClick(temp_input, Qt.Key_PageUp, Qt.AltModifier)
        assert len(operations) == 22 and window._input_bank == "line"
        temp_input.hide()
        focus.setFocus()
        app.processEvents()
        if target := os.environ.get("SRB_INPUTS_SCREENSHOT"):
            window._refresh_input_mouse_buttons()
            app.processEvents()
            assert window.grab().save(target)

        # Armar fuentes independientes desde el Planificador, sin hardware:
        # línea 4 conserva ranura 14, línea 10 usa 20. Comprobar apertura,
        # cierre del destino 10 y retiro de ambos detectores, sin tocar línea 4.
        import numpy as np
        tone_inputs = []
        class ToneProbe:
            def __init__(self, callback, *, device, **kwargs):
                self.callback, self.device, self.closed = callback, device, False
                tone_inputs.append(self)
            def start(self):
                pass
            def close(self):
                self.closed = True
        cfg = product.audio_config
        cfg.line4_device_id, cfg.line10_device_id = 4, 10
        with patch.object(product, "_open_tone_input", ToneProbe), \
             patch.object(product, "_shared_audio_settings", return_value=None), \
             patch.object(product, "DTMFDetector", return_value=SimpleNamespace(process_chunk=lambda _: True)):
            window._arm_line_event_tones(10, {"connection_enabled": True, "connection_source_number": 10,
                                              "dtmf_enabled": True, "disconnect_source_number": 4})
            assert set(window._external_event_tone_callbacks) == {14, 20}
            by_device = {probe.device: probe for probe in tone_inputs}
            assert set(by_device) == {4, 10}
            pcm = np.zeros((160, 1), dtype=np.float32)
            by_device[10].callback(pcm, 160, None, None)
            window._poll_tone_actions()
            assert operations[-1] == ("line", 10, True)
            by_device[4].callback(pcm, 160, None, None)
            window._poll_tone_actions()
            assert operations[-1] == ("line", 10, False) and engine.line_streams[4].is_active
            assert not window._external_event_tone_callbacks and all(p.closed for p in tone_inputs)

        legacy = Path(tmp) / "legacy.json"
        legacy.write_text(json.dumps({"playlist": ["legacy.wav"], "audio": {
            "mics": {"1": {"device_id": 17, "volume": 77}},
            "lines": {"4": {"device_id": 42, "preamp_db": -7, "send_encoder": False}},
            "output_routes": {"monitor": {"line_4": False}},
            "ducking_voice_sources": ["mic_1", "line_4"]}}), encoding="utf-8")
        cfg = product.audio_config
        assert product.ConfigManager.load(engine, path=str(legacy)) == ["legacy.wav"]
        assert (cfg.mic1_device_id, cfg.mic1_volume, cfg.line4_device_id, cfg.line4_preamp_db) == (17, 77, 42, -7)
        assert not cfg.line4_send_encoder and not cfg.output_routes["monitor"]["line_4"]
        assert cfg.ducking_voice_sources == ["mic_1", "line_4"]
        cfg.line10_preamp_db = 9
        cfg.mic10_device_id = 23
        cfg.output_routes["monitor2"]["mic_10"] = False
        assert product.ConfigManager.save(engine, path=str(legacy))
        saved = json.loads(legacy.read_text(encoding="utf-8"))
        assert set(saved["audio"]["mics"]) == set(map(str, range(1, 11))) == set(saved["audio"]["lines"])
        assert saved["audio"]["mics"]["10"]["device_id"] == 23 and saved["audio"]["lines"]["10"]["preamp_db"] == 9
        assert not saved["audio"]["output_routes"]["monitor2"]["mic_10"] and saved["playlist"] == ["legacy.wav"]
        assert saved["audio"]["lines"]["4"]["device_id"] == 42
        print("PASS entradas Qt 10+10: teclado por zona, 0=10, selector sin audio, Herramientas sin las tres entradas, foco, botones, teclas existentes, tonos de líneas 4/10 y perfil antiguo", flush=True)
    finally:
        engine.mic_streams, engine.line_streams = real_streams
        window.hide()
        engine.shutdown()
        for handler in tuple(logging.getLogger().handlers):
            filename = getattr(handler, "baseFilename", None)
            if filename and Path(filename).resolve().is_relative_to(Path(tmp).resolve()):
                logging.getLogger().removeHandler(handler)
                handler.close()
