"""Press the real recording shortcuts while an isolated mix writes WAV files."""
import datetime as dt
import logging
import os
from pathlib import Path
import sys
import tempfile
import time
from unittest.mock import patch

import numpy as np
from PySide6.QtCore import QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QLineEdit
import soundfile as sf

root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root))
with tempfile.TemporaryDirectory(prefix='srb-rec-elapsed-', ignore_cleanup_errors=True) as tmp:
    mode = sys.argv[1] if len(sys.argv) > 1 else "native"
    assert mode in ("native", "fallback"), mode
    os.environ.update(LOCALAPPDATA=tmp, APPDATA=tmp, SRB_MAIN_DATA_DIR=tmp)
    sys.argv[:] = [sys.argv[0], '--profile', 'RecordingElapsedLab']
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager, '_init_speech', lambda _: None):
        import main_app as m
    import native_mixer
    if mode == "fallback":
        native_mixer.NativeRecordingWriter.open = classmethod(lambda *_: None)
    elif sys.platform != 'win32':
        # Exercise the real native writer on Linux too, without broadening the
        # product's Windows-only automatic selection of that writer.
        def open_native(cls, backend, source):
            file = int(backend._ffi.cast('uintptr_t', source._file))
            write = int(backend._ffi.cast('uintptr_t', backend._snd.sf_writef_float))
            return cls(native_mixer._lib, source, file, write)
        native_mixer.NativeRecordingWriter.open = classmethod(open_native)
    from recording_schedule import SETTINGS_KEY
    from stream_encoder import encoder_manager
    for name in ('_startup_services', '_start_configured_remote_server', '_start_remote_services', '_check_updates'):
        setattr(m.RadioAutomationMainWindow, name, lambda *_: None)
    if sys.platform != 'win32':
        m.NativeBusQueue.open = classmethod(lambda cls, frames, cap: cls(native_mixer._lib, frames, cap))
    m.sd.query_devices = lambda *_, **__: []
    sys.excepthook = sys.__excepthook__
    spoken = []
    m.accessibility.speak_player = lambda text, **_: spoken.append(text)
    app = QApplication([])
    window = m.RadioAutomationMainWindow()
    engine = window.audio_engine
    for name in ('clock_timer', '_presenter_timer', '_tone_timer', '_ddns_timer', 'relay_title_timer', '_update_timer', '_duration_refresh_timer'):
        getattr(window, name).stop()
    encoder_manager.stop_auto_connect()
    recorder = engine.recorder
    recorder.output_dir = str(Path(tmp) / 'recorded')
    recorder.format = 'WAV'
    recorder.split_enabled = True
    recorder.split_interval_minutes = .012
    fs = engine.master_bus.sample_rate
    track = Path(tmp) / 'tone.wav'
    audio = .23 * np.sin(2*np.pi*523*np.arange(20*fs)/fs)
    sf.write(track, np.column_stack((audio,audio)), fs)
    def pump_until(predicate, timeout=5):
        deadline = time.monotonic() + timeout
        while not predicate() and time.monotonic() < deadline:
            app.processEvents()
            window._update_record_button()
            time.sleep(.005)
        assert predicate(), (spoken, recorder.recorded_seconds())
    def press(mod=Qt.NoModifier):
        QTest.keyClick(QApplication.focusWidget(), Qt.Key_R, mod)
        app.processEvents()
    def query(expected):
        spoken.clear()
        press(Qt.ShiftModifier)
        announcements = [line for line in spoken if line.startswith(("Tiempo grabado:", "No hay ninguna grabación"))]
        assert announcements == [expected], spoken
    try:
        window.show()
        app.setActiveWindow(window)
        window.deck_principal_list.setFocus()
        pump_until(lambda: window.isActiveWindow() and window.deck_principal_list.hasFocus())
        query('No hay ninguna grabación en curso')
        label = window._record_duration_label
        assert label.isHidden() and label.focusPolicy() == Qt.NoFocus
        assert not list(Path(recorder.output_dir).glob('*.wav'))
        window._playlist_replace([str(track)], None, window.deck_principal_list, announce=False)
        window.deck_principal_list.setCurrentRow(0)
        window._play_deck(1)
        press()
        pump_until(lambda: recorder.is_recording)
        assert (recorder._native_writer is not None) == (mode == "native"), mode
        opened = recorder.current_file
        pump_until(lambda: recorder.recorded_seconds() == 1 and recorder.current_file != opened)
        query('Tiempo grabado: 1 segundo')
        assert recorder.is_recording and recorder.current_file != opened
        pump_until(lambda: recorder.recorded_seconds() == 2)
        query('Tiempo grabado: 2 segundos')
        window._update_record_button()
        app.processEvents()
        assert label.isVisible() and label.text() == 'Tiempo grabado: 00:00:02', label.text()
        assert label.geometry().left() > window.btn_record.geometry().right()
        if shot := os.environ.get('SRB_RECORDING_DURATION_SCREENSHOT'):
            button = window.btn_record
            size = window.size()
            y = button.mapTo(window, button.rect().topLeft()).y()
            grab_rect = QRect(0, max(0, y - 46), size.width(), min(110, size.height() - max(0, y - 46)))
            assert window.grab(grab_rect).save(shot)
        press()
        assert not recorder.is_recording and label.isHidden()
        query('No hay ninguna grabación en curso')
        parts = sorted(Path(recorder.output_dir).glob('*.wav'))
        assert len(parts) >= 3 and all(sf.info(p).samplerate == fs for p in parts), parts
        written = np.concatenate([sf.read(p)[0][:,0] for p in parts])
        assert len(written) >= 2*fs and np.max(np.abs(written)) > .12
        press()
        assert recorder.recorded_seconds() == 0
        query('Tiempo grabado: 0 segundos')
        press()
        assert not recorder.is_recording
        # The same action works for an automatically started session.
        engine.system_settings[SETTINGS_KEY] = {'enabled': True, 'windows': [dict(
            enabled=True, name='Ensayo', kind='weekly', days=[0], start='12:00', end='12:02')]}
        now = [dt.datetime(2026, 12, 14, 12, 0)]
        m.native_clock.now = lambda: now[0]
        window._tick_automatic_recording()
        assert recorder.is_recording
        # Moving the scheduler's wall clock by a minute does not add silent seconds.
        now[0] += dt.timedelta(minutes=1)
        query('Tiempo grabado: 0 segundos')
        assert recorder.is_recording
        now[0] += dt.timedelta(minutes=1)
        window._tick_automatic_recording()
        assert not recorder.is_recording
        query('No hay ninguna grabación en curso')
        with patch.object(recorder, 'recorded_seconds', return_value=3661):
            query('Tiempo grabado: 1 hora, 1 minuto y 1 segundo')
        dialog = QDialog(window)
        field = QLineEdit(dialog)
        dialog.setModal(True)
        dialog.show()
        field.setFocus()
        pump_until(lambda: QApplication.activeModalWidget() is dialog)
        spoken.clear()
        QTest.keyClick(field, Qt.Key_R, Qt.ShiftModifier)
        app.processEvents()
        assert not spoken and not recorder.is_recording
        dialog.close()
        print('PASS Mayús+R grabación: tecla real, WAV escrito y dividido, sesión nueva, grabación automática y sin grabación; contador visible fuera de Tab', mode, flush=True)
    finally:
        encoder_manager.encoders = []
        engine.shutdown()
        logging.shutdown()
