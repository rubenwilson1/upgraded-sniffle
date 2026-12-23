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
        add = next(b for b in panel.findChildren(QPushButton) if b.text() == 'Añadir franja clásica')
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
        def rule():
            group = app.activeModalWidget()
            group.name.setFocus()
            QTest.keyClicks(group.name, 'Programa de prueba')
            QTest.keyClick(group.name, Qt.Key_Tab)
            focused = app.focusWidget()
            assert focused is group.active, (type(focused).__name__, focused.accessibleName() if focused else '')
            QTest.keyClick(group.active, Qt.Key_Space)
            assert not group.active.isChecked()
            QTest.keyClick(group.active, Qt.Key_Space)
            assert group.active.isChecked()
            QTest.keyClick(group.active, Qt.Key_Tab)
            assert app.focusWidget() is group.listing
            QTest.keyClick(group.listing, Qt.Key_Tab)
            add_slot = next(b for b in group.findChildren(QPushButton) if b.text() == 'Añadir horario')
            assert app.focusWidget() is add_slot
            errors = []
            def fill_slot(action, hours, minutes, date_only=False):
                editor = app.activeModalWidget()
                try:
                    accessible_action = QAccessible.queryAccessibleInterface(editor.action)
                    assert accessible_action.role() == QAccessible.Role.ComboBox
                    assert accessible_action.text(QAccessible.Text.Value) == 'Selecciona una acción'
                    editor.action.setFocus()
                    for _ in range(1 if action == 'start' else 2):
                        QTest.keyClick(editor.action, Qt.Key_Down)
                    assert editor.action.currentData() == action
                    QTest.keyClick(editor.action, Qt.Key_Tab)
                    assert app.focusWidget() is editor.hours
                    assert 'Horas de 0 a 23' in QAccessible.queryAccessibleInterface(editor.hours).text(QAccessible.Text.Name)
                    QTest.keyClicks(editor.hours, hours)
                    QTest.keyClick(editor.hours, Qt.Key_Tab)
                    assert app.focusWidget() is editor.minutes
                    assert 'Minutos de 0 a 59' in QAccessible.queryAccessibleInterface(editor.minutes).text(QAccessible.Text.Name)
                    editor.minutes.clear()
                    QTest.keyClicks(editor.minutes, minutes)
                    if date_only:
                        editor.pick_date.setDate(QDate(2026, 12, 28))
                        add_date = next(b for b in editor.findChildren(QPushButton) if b.text() == 'Añadir fecha')
                        QTest.keyClick(add_date, Qt.Key_Space)
                        assert editor.dates.currentItem().text() == '2026-12-28'
                    else:
                        QTest.keyClick(editor.days[0], Qt.Key_Space)
                    if shot := os.environ.get('SRB_REC_SLOT_SHOT'):
                        assert editor.grab().save(shot)
                    QTest.keyClick(editor.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok), Qt.Key_Space)
                except Exception as exc:
                    errors.append(exc)
                    editor.reject()
            for action, hours, minutes, date_only in (('start', '9, 10', '0, 30', False), ('stop', '9, 10', '25, 55', True)):
                QTimer.singleShot(40, lambda a=action, h=hours, m=minutes, d=date_only: fill_slot(a, h, m, d))
                add_slot.setFocus()
                QTest.keyClick(add_slot, Qt.Key_Space)
                if errors:
                    raise errors[0]
            assert group.listing.count() == 2
            if shot := os.environ.get('SRB_REC_GROUP_SHOT'):
                assert group.grab().save(shot)
            QTest.keyClick(group.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok), Qt.Key_Space)
        add_with_keyboard(rule)
        assert panel.listing.count() == 3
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
        assert saved_system[ACTIONS_KEY][0]['times'] == ['09:00', '09:30', '10:00', '10:30']
        assert saved_system[ACTIONS_KEY][1]['times'] == ['09:25', '09:55', '10:25', '10:55']
        start_rule, stop_rule = saved_system[ACTIONS_KEY]
        assert start_rule['group_id'] == stop_rule['group_id'] and start_rule['name'] == stop_rule['name'] == 'Programa de prueba'
        assert start_rule['days'] == [0] and not stop_rule['days'] and stop_rule['dates'] == ['2026-12-28']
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
        # On the same device a very short synthetic division would rotate manual files.
        engine.recorder.split_enabled = True
        engine.recorder.split_interval_minutes = .005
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
        pump(.75)
        window._manual_toggle_recording()
        assert not engine.recorder.is_recording
        assert len(set((root / 'recorded').glob('*.wav')) - set(recordings)) >= 2
        # Repeat a short explicitly dated capture in the requested format.
        engine.recorder.format = 'MP3'
        engine.recorder.output_dir = str(root / 'recorded-mp3')
        engine.system_settings[ACTIONS_KEY] = [dict(name='MP3 de prueba', active=True,
            group_id='mp3-01', days=[], dates=['2026-12-29'], times=[when], action=action)
            for when, action in (('00:00', 'start'), ('00:25', 'stop'))]
        window._playlist_replace([str(wav)], None, window.deck_principal_list, announce=False)
        window.deck_principal_list.setCurrentRow(0)
        window._play_deck(1)
        pump(.25)
        now[0] = dt.datetime(2026, 12, 29, 0, 0)
        window._tick_automatic_recording()
        assert engine.recorder.is_recording and engine.recorder.format == 'MP3'
        pump(.70)
        now[0] = dt.datetime(2026, 12, 29, 0, 25)
        window._tick_automatic_recording()
        assert not engine.recorder.is_recording
        mp3, = list((root / 'recorded-mp3').iterdir())
        data, rate = sf.read(mp3)
        assert mp3.suffix == '.mp3' and rate == fs and len(data) > fs // 2
        assert np.max(np.abs(data)) > .10
        print('PASS GROUP MP3: dated capture starts and stops explicitly, remains one MP3 file', flush=True)
        print('PASS GROUP RECORDING: multiple hours and minutes, weekday and date, explicit actions, no automatic split; manual split preserved', flush=True)
        print('PASS ACTION RECORDING: two WAV captures, protected manual recording, unchanged legacy rules', flush=True)

    finally:
        encoder_manager.encoders = []
        engine.shutdown()
        lg = logging.getLogger()
        for handler in tuple(lg.handlers):
            if getattr(handler, 'baseFilename', None) and Path(handler.baseFilename).is_relative_to(root):
                lg.removeHandler(handler)
                handler.close()
