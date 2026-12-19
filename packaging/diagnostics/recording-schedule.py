"""Run a real local recording from a separate Audio schedule with an isolated profile."""
from pathlib import Path
from tempfile import TemporaryDirectory
import datetime as dt
import logging
import json
import os
import sys
import time
from unittest.mock import patch

import numpy as np
import soundfile as sf
from PySide6.QtCore import QDate, QTimer, Qt
from PySide6.QtGui import QAccessible
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QPushButton

with TemporaryDirectory(prefix='srb-rec-hours-') as local:
    root = Path(local)
    os.environ.update(LOCALAPPDATA=local, APPDATA=local, SRB_MAIN_DATA_DIR=local)
    sys.argv[:] = [sys.argv[0], '--profile', 'RecordingScheduleLab']
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager, '_init_speech', lambda self: None):
        import main_app as m
    import native_mixer
    from stream_encoder import encoder_manager
    from recording_schedule import SETTINGS_KEY
    sys.excepthook = sys.__excepthook__
    for key in ('_startup_services', '_start_configured_remote_server', '_start_remote_services', '_check_updates'):
        setattr(m.RadioAutomationMainWindow, key, lambda *_, **__: None)
    if sys.platform != 'win32':
        m.NativeBusQueue.open = classmethod(lambda cls, frames, cap: cls(native_mixer._lib, frames, cap))
    m.sd.query_devices = lambda *_, **__: []
    m.accessibility.speak_player = lambda *_, **__: None
    app = QApplication([])
    window = m.RadioAutomationMainWindow()
    engine = window.audio_engine
    for timer in ('clock_timer', '_presenter_timer', '_tone_timer', '_ddns_timer', 'relay_title_timer', '_update_timer'):
        getattr(window, timer).stop()
    encoder_manager.stop_auto_connect()
    engine.scheduler_paused = True
    now = [dt.datetime(2026, 12, 19, 23, 58)]
    m.native_clock.now = lambda: now[0]
    def go(dialog):
        outer = dialog.tabs
        assert 'Grabador local' not in [outer.tabText(i) for i in range(outer.count())]
        outer.setCurrentIndex(next(i for i in range(outer.count()) if outer.tabText(i) == 'Audio'))
        audio = outer.currentWidget()
        idx = next(i for i in range(audio.count()) if audio.tabText(i) == 'Grabador local')
        audio.setCurrentIndex(idx)
        app.processEvents()
        assert dialog.txt_rec_dir.isVisible()
        audio.tabBar().setFocus(Qt.TabFocusReason)
        QTest.keyClick(audio.tabBar(), Qt.Key_Right)
        assert audio.tabText(audio.currentIndex()) == 'Grabación automática'
        return dialog.recording_schedule_panel
    def pump(seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            app.processEvents()
            time.sleep(.005)
    try:
        dialog = m.AudioSettingsDialog(window)
        dialog.show()
        panel = go(dialog)
        assert not panel.enabled.isChecked()
        name = QAccessible.queryAccessibleInterface(panel.listing).text(QAccessible.Text.Name)
        assert name == 'Horarios de grabación automática', name
        add = next(b for b in panel.findChildren(QPushButton) if b.text() == 'Añadir horario')
        def fill():
            editor = app.activeModalWidget()
            editor.name.setFocus()
            QTest.keyClicks(editor.name, 'Programa nocturno')
            QTest.keyClick(editor.name, Qt.Key_Tab)
            assert app.focusWidget() is editor.start
            QTest.keyClicks(editor.start, '23:59')
            QTest.keyClick(editor.start, Qt.Key_Tab)
            QTest.keyClicks(editor.end, '00:01')
            QTest.keyClick(editor.end, Qt.Key_Tab)
            assert app.focusWidget() is editor.active
            QTest.keyClick(editor.active, Qt.Key_Tab)
            assert app.focusWidget() is editor.mark_days
            assert QAccessible.queryAccessibleInterface(editor.mark_days).text(QAccessible.Text.Name) == 'Marcar todos los días de la semana'
            QTest.keyClick(editor.mark_days, Qt.Key_Space)
            assert all(day.isChecked() for day in editor.days)
            QTest.keyClick(editor.mark_days, Qt.Key_Tab)
            assert app.focusWidget() is editor.clear_days
            QTest.keyClick(editor.clear_days, Qt.Key_Space)
            assert not any(day.isChecked() for day in editor.days)
            QTest.keyClick(editor.clear_days, Qt.Key_Tab)
            assert app.focusWidget() is editor.days[0]
            QTest.keyClick(editor.days[0], Qt.Key_Space)
            editor.pick_date.setDate(QDate(2026, 12, 19))
            add_date = next(b for b in editor.findChildren(QPushButton) if b.text() == 'Añadir fecha')
            QTest.keyClick(add_date, Qt.Key_Space)
            if shot := os.environ.get('SRB_REC_DATES_SHOT'):
                assert editor.grab().save(shot)
            QTest.keyClick(editor.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok), Qt.Key_Space)
        QTimer.singleShot(40, fill)
        add.setFocus()
        QTest.keyClick(add, Qt.Key_Space)
        QTest.keyClick(panel.enabled, Qt.Key_Space)
        assert panel.listing.count() == 1 and 'Lunes, 2026-12-19' in panel.listing.item(0).text()
        assert SETTINGS_KEY not in engine.system_settings
        if shot := os.environ.get('SRB_REC_PANEL_SHOT'):
            assert dialog.grab().save(shot)
        dialog.txt_rec_dir.setText(str(root / 'recorded'))
        dialog.combo_rec_format.setCurrentText('WAV')
        assert dialog.save_settings(engine, playlist_items=[])
        cfg = engine.system_settings[SETTINGS_KEY]
        assert cfg['enabled'] and cfg['windows'][0]['dates'] == ['2026-12-19']
        disk_cfg = json.loads(Path(m.CONFIG_JSON_PATH).read_text(encoding='utf-8'))['system'][SETTINGS_KEY]
        assert disk_cfg == cfg
        dialog.hide()
        reopened = m.AudioSettingsDialog(window)
        assert reopened.recording_schedule_panel.value() == cfg
        fs = engine.master_bus.sample_rate
        samples = np.arange(fs * 5) / fs
        wav = root / 'music-test.wav'
        sf.write(wav, np.tile((.22 * np.sin(2 * np.pi * 523 * samples))[:,None], (1,2)), fs)
        window._playlist_replace([str(wav)], None, window.deck_principal_list, announce=False)
        window.list_tracks.setCurrentRow(0)
        window.deck_principal_list.setCurrentRow(0)
        window._play_deck(1)
        pump(.35)
        window._tick_automatic_recording()
        assert not engine.recorder.is_recording
        now[0] = dt.datetime(2026, 12, 19, 23, 59)
        window._tick_automatic_recording()
        assert engine.recorder.is_recording and engine.scheduler_paused
        pump(.65)
        now[0] = dt.datetime(2026, 12, 20, 0, 0)
        window._tick_automatic_recording()
        assert engine.recorder.is_recording
        pump(.65)
        now[0] = dt.datetime(2026, 12, 20, 0, 1)
        window._tick_automatic_recording()
        assert not engine.recorder.is_recording
        only, = list((root / 'recorded').glob('*.wav'))
        pcm, actual_rate = sf.read(only)
        assert actual_rate == fs and len(pcm) > fs // 2
        t = np.arange(len(pcm)) / fs
        amplitude = abs(np.mean(pcm[:,0] * np.exp(-2j * np.pi * 523 * t))) * 2
        assert amplitude > .13, amplitude
        print('PASS grabación automática: Audio, Marcar y Desmarcar antes de los días; WAV real cruza medianoche sin Planificador', len(pcm), round(float(amplitude), 3))
    finally:
        encoder_manager.encoders = []
        engine.shutdown()
        lg = logging.getLogger()
        for handler in tuple(lg.handlers):
            if getattr(handler, 'baseFilename', None) and Path(handler.baseFilename).is_relative_to(root):
                lg.removeHandler(handler)
                handler.close()
