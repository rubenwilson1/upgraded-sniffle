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
    from recording_actions import SETTINGS_KEY as ACTIONS_KEY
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
        assert 'Grabación automática' not in [audio.tabText(i) for i in range(audio.count())]
        recorder_page = audio.currentWidget()
        panel = dialog.recording_schedule_panel
        assert recorder_page.isAncestorOf(panel) and recorder_page.isAncestorOf(dialog.txt_rec_dir)
        assert [recorder_page.tabText(i) for i in range(recorder_page.count())] == [
            'Archivo y formato', 'Procesamiento', 'División y horarios']
        assert panel.parentWidget().title() == 'Grabación automática'
        recorder_page.tabBar().setFocus(Qt.TabFocusReason)
        QTest.keyClick(recorder_page.tabBar(), Qt.Key_Right)
        QTest.keyClick(recorder_page.tabBar(), Qt.Key_Right)
        assert recorder_page.tabText(recorder_page.currentIndex()) == 'División y horarios'
        dialog.spin_split_mins.setFocus(Qt.TabFocusReason)
        QTest.keyClick(dialog.spin_split_mins, Qt.Key_Tab)
        assert app.focusWidget() is panel.enabled, app.focusWidget()
        assert audio.currentWidget() is recorder_page
        assert QAccessible.queryAccessibleInterface(panel.enabled).text(QAccessible.Text.Name) == 'Activar grabación automática'
        return panel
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
            assert app.focusWidget() is editor.continuous
            QTest.keyClick(editor.continuous, Qt.Key_Tab)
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
        def add_with_keyboard(callback):
            errors = []
            def run():
                try:
                    callback()
                except Exception as exc:
                    errors.append(exc)
                    app.activeModalWidget().reject()
            QTimer.singleShot(40, run)
            add.setFocus()
            QTest.keyClick(add, Qt.Key_Space)
            if errors:
                raise errors[0]
        add_with_keyboard(fill)
        QTest.keyClick(panel.enabled, Qt.Key_Space)
        assert panel.listing.count() == 1 and 'Lunes, 2026-12-19' in panel.listing.item(0).text()
        def fill_continuous():
            editor = app.activeModalWidget()
            editor.name.setText('Ensayo de 42 horas')
            editor.start.setText('12:00')
            editor.end.setText('06:00')
            editor.continuous.setFocus()
            QTest.keyClick(editor.continuous, Qt.Key_Space)
            assert not editor.mark_days.isVisible()
            QTest.keyClick(editor.continuous, Qt.Key_Tab)
            assert app.focusWidget() is editor.range_start
            editor.range_start.setDate(QDate(2026, 12, 24))
            for _ in range(4):
                if app.focusWidget() is editor.range_end:
                    break
                QTest.keyClick(editor.range_start, Qt.Key_Tab)
            assert app.focusWidget() is editor.range_end, app.focusWidget()
            editor.range_end.setDate(QDate(2026, 12, 26))
            if shot := os.environ.get('SRB_REC_RANGE_SHOT'):
                assert editor.grab().save(shot)
            QTest.keyClick(editor.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok), Qt.Key_Space)
        add_with_keyboard(fill_continuous)
        assert panel.listing.count() == 2
        assert 'Del 24/12/2026 a las 12:00 al 26/12/2026 a las 06:00' in panel.listing.item(1).text()
        assert SETTINGS_KEY not in engine.system_settings
        if shot := os.environ.get('SRB_REC_PANEL_SHOT'):
            assert dialog.grab().save(shot)
        dialog.txt_rec_dir.setText(str(root / 'recorded'))
        dialog.combo_rec_format.setCurrentText('WAV')
        assert dialog.save_settings(engine, playlist_items=[])
        cfg = engine.system_settings[SETTINGS_KEY]
        assert cfg['enabled'] and cfg['windows'][0]['dates'] == ['2026-12-19']
        assert cfg['windows'][1]['start_date'] == '2026-12-24' and cfg['windows'][1]['end_date'] == '2026-12-26'
        disk_cfg = json.loads(Path(m.CONFIG_JSON_PATH).read_text(encoding='utf-8'))['system'][SETTINGS_KEY]
        assert disk_cfg == cfg
        dialog.hide()
        reopened = m.AudioSettingsDialog(window)
        reopened.show()
        assert go(reopened).value() == cfg
        reopened.hide()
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
        only.unlink()
        for when, should_record in (('2026-12-24T11:59', False), ('2026-12-24T12:00', True),
                                    ('2026-12-25T00:00', True), ('2026-12-26T00:00', True),
                                    ('2026-12-26T05:59', True), ('2026-12-26T06:00', False)):
            now[0] = dt.datetime.fromisoformat(when)
            window._tick_automatic_recording()
            assert engine.recorder.is_recording is should_record, when
            pump(.24)
        output, = list((root / 'recorded').glob('*.wav'))
        pcm, actual_rate = sf.read(output)
        assert actual_rate == fs and len(pcm) > fs // 2
        t = np.arange(len(pcm)) / fs
        amplitude = abs(np.mean(pcm[:,0] * np.exp(-2j * np.pi * 523 * t))) * 2
        assert amplitude > .13, amplitude
        print('PASS Grabador local sin pestaña nueva; intervalo continuo de 42 horas de reloj, una sesión WAV y dos medianoches', len(pcm), round(float(amplitude), 3))
        output.unlink()

        # Use the real UI, profile and recorder. The fixture clock advances
        # without changing the host clock or using the scheduler/air chain.
        editor_dialog = m.AudioSettingsDialog(window)
        editor_dialog.show()
        panel = go(editor_dialog)
        add = next(b for b in panel.findChildren(QPushButton) if b.text() == 'Añadir regla')
        def rule(name, action, hours):
            editor = app.activeModalWidget()
            editor.name.setText(name)
            editor.name.setFocus()
            QTest.keyClick(editor.name, Qt.Key_Tab)
            assert app.focusWidget() is editor.action
            accessible_action = QAccessible.queryAccessibleInterface(editor.action)
            assert accessible_action.role() == QAccessible.Role.ComboBox
            assert 'Acción de la regla' in accessible_action.text(QAccessible.Text.Description)
            assert accessible_action.text(QAccessible.Text.Value) in ('Iniciar grabación', 'Detener grabación')
            editor.action.setCurrentIndex(editor.action.findData(action))
            QTest.keyClick(editor.action, Qt.Key_Tab)
            assert app.focusWidget() is editor.times
            QTest.keyClicks(editor.times, hours)
            editor.days[0].setChecked(True)
            editor.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok).click()
        add_with_keyboard(lambda: rule('Inicio de prueba', 'start', '09:00, 09:30'))
        add_with_keyboard(lambda: rule('Fin de prueba', 'stop', '09:25, 09:55, 10:55'))
        assert panel.listing.count() == 4
        assert panel.value() == cfg
        panel.listing.setCurrentRow(2)
        assert panel.toggle.text() == 'Desactivar'
        panel.toggle.setFocus()
        QTest.keyClick(panel.toggle, Qt.Key_Space)
        assert 'Desactivada' in panel.listing.currentItem().text()
        QTest.keyClick(panel.toggle, Qt.Key_Space)
        assert 'Activa' in panel.listing.currentItem().text()
        assert ACTIONS_KEY not in engine.system_settings
        assert editor_dialog.save_settings(engine, playlist_items=[])
        saved_system = json.loads(Path(m.CONFIG_JSON_PATH).read_text(encoding='utf-8'))['system']
        assert saved_system[SETTINGS_KEY] == cfg
        assert [row['action'] for row in saved_system[ACTIONS_KEY]] == ['start', 'stop']
        assert saved_system[ACTIONS_KEY][0]['times'] == ['09:00', '09:30']
        assert saved_system[ACTIONS_KEY][1]['times'] == ['09:25', '09:55', '10:55']
        editor_dialog.hide()
        checked = m.AudioSettingsDialog(window)
        checked.show()
        assert go(checked).action_value() == saved_system[ACTIONS_KEY]
        checked.hide()

        window._playlist_replace([str(wav)], None, window.deck_principal_list, announce=False)
        window.list_tracks.setCurrentRow(0)
        window.deck_principal_list.setCurrentRow(0)
        window._play_deck(1)
        pump(.25)
        for when, recording in (('09:00', True), ('09:25', False), ('09:30', True), ('09:55', False)):
            now[0] = dt.datetime.fromisoformat('2026-12-28T' + when)
            window._tick_automatic_recording()
            assert engine.recorder.is_recording is recording, when
            pump(.65)
        recordings = sorted((root / 'recorded').glob('*.wav'))
        assert len(recordings) == 2, recordings
        for recording in recordings:
            pcm, actual_rate = sf.read(recording)
            assert actual_rate == fs and len(pcm) > fs // 2
            t = np.arange(len(pcm)) / fs
            amplitude = abs(np.mean(pcm[:,0] * np.exp(-2j * np.pi * 523 * t))) * 2
            assert amplitude > .13, amplitude
        window._manual_toggle_recording()
        assert engine.recorder.is_recording
        now[0] = dt.datetime.fromisoformat('2026-12-28T10:55')
        window._tick_automatic_recording()
        assert engine.recorder.is_recording
        window._manual_toggle_recording()
        assert not engine.recorder.is_recording
        print('PASS ACTION RECORDING: two WAV captures, protected manual recording, unchanged legacy rules', flush=True)

    finally:
        encoder_manager.encoders = []
        engine.shutdown()
        lg = logging.getLogger()
        for handler in tuple(lg.handlers):
            if getattr(handler, 'baseFilename', None) and Path(handler.baseFilename).is_relative_to(root):
                lg.removeHandler(handler)
                handler.close()
