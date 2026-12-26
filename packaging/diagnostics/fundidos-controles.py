"""Exercise visible fade controls in a new, disconnected profile. Not an NVDA test."""
import json
import logging
import math
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

from PySide6.QtCore import QLocale, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QDialogButtonBox, QDoubleSpinBox, QPushButton, QTabWidget

with tempfile.TemporaryDirectory(prefix='srb-fade-controls-', ignore_cleanup_errors=True) as tmp:
    root = Path(tmp)
    os.environ.update(LOCALAPPDATA=tmp, APPDATA=tmp, SRB_MAIN_DATA_DIR=tmp)
    sys.argv[:] = [sys.argv[0], '--profile', 'FadeControlsLab']
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager, '_init_speech', lambda self: None):
        import main_app as m
    sys.excepthook = sys.__excepthook__
    for method in ('_startup_services', '_start_configured_remote_server', '_start_remote_services', '_check_updates'):
        setattr(m.RadioAutomationMainWindow, method, lambda *_, **__: None)
    m.accessibility.speak_player = lambda *_, **__: None
    if sys.platform != "win32":
        m.sd.query_devices = lambda *_, **__: []
    if os.environ.get("SRB_LAB_SPANISH_NUMBERS") == "1":
        QLocale.setDefault(QLocale("es_ES"))
    app = QApplication([])
    main = m.RadioAutomationMainWindow()
    engine = main.audio_engine
    for name in ('clock_timer', '_presenter_timer', '_tone_timer'):
        getattr(main, name).stop()
    music = root / 'music'
    music.mkdir()
    engine.folder_fades = [dict(name='Regla de prueba', type='Música', folder=str(music),
                                enabled=True, recursive=True, exclude_silence=False,
                                overlap=.80, **{'in': 0., 'out': .10})]
    engine.fade_settings.update(out=.10, overlap=.10, **{'in': 0.})
    engine.time_fades.update(overlap=3.)
    engine.immediate_music_handoff_seconds = .27
    synthetic_profile = Path(m.CONFIG_JSON_PATH)
    assert synthetic_profile.is_relative_to(root)

    def choose_panel(spin):
        child = spin
        while child is not None:
            tab = child.parentWidget()
            if isinstance(tab, QTabWidget):
                for n in range(tab.count()):
                    if tab.widget(n).isAncestorOf(spin) or tab.widget(n) is spin:
                        tab.setCurrentIndex(n)
                        break
            child = tab
        app.processEvents()

    def enter(spin, label, before, after):
        choose_panel(spin)
        assert spin.isVisible() and spin.isEnabled() and spin.focusPolicy() & Qt.TabFocus, label
        assert spin.accessibleName() == label, spin.accessibleName()
        assert math.isclose(spin.value(), before, abs_tol=1e-9)
        assert spin.decimals() == 2
        assert math.isclose(spin.singleStep(), .10, abs_tol=1e-9)
        spin.setFocus()
        edit = spin.lineEdit()
        QTest.keyClick(edit, Qt.Key_A, Qt.ControlModifier)
        QTest.keyClicks(edit, spin.locale().toString(after, 'f', 2))
        QTest.keyClick(edit, Qt.Key_Tab)
        spin.interpretText()
        assert math.isclose(spin.value(), after, abs_tol=1e-9), (spin.text(), spin.value())

    def check_zero_and_steps(spin):
        choose_panel(spin)
        spin.setValue(0.)
        edit = spin.lineEdit()
        edit.setFocus()
        QTest.keyClick(edit, Qt.Key_Down)
        assert spin.value() == 0.
        for tenth in range(1, 11):
            QTest.keyClick(edit, Qt.Key_Up)
            assert math.isclose(spin.value(), tenth/10, abs_tol=1e-9), (spin.text(), spin.value())
            assert spin.text() == spin.locale().toString(tenth/10, 'f', 1), spin.text()
        spin.setValue(.15)
        assert spin.text() == spin.locale().toString(.15, 'f', 2), spin.text()
        for key, expected in ((Qt.Key_Up, .20), (Qt.Key_Down, .10)):
            spin.setValue(.15)
            QTest.keyClick(edit, key)
            assert math.isclose(spin.value(), expected, abs_tol=1e-9), (spin.text(), spin.value())
        spin.setValue(.10)

    def edit_rule(dialog, before, after):
        opened = []
        def exec_case(win):
            opened.append(win.windowTitle())
            win.show()
            app.processEvents()
            if len(opened) == 1:
                win.findChild(m.QListWidget).setCurrentRow(0)
                next(button for button in win.findChildren(QPushButton) if button.text() == 'Editar carpeta').click()
            else:
                spins = win.findChildren(QDoubleSpinBox)
                assert {spin.accessibleName() for spin in spins} == {
                    'Fundido de entrada (segundos)', 'Fundido de salida (segundos)'}
                output = next(spin for spin in spins if spin.accessibleName() == 'Fundido de salida (segundos)')
                if before == .10:
                    check_zero_and_steps(output)
                enter(output, 'Fundido de salida (segundos)', before, after)
                if screenshot := os.environ.get('SRB_LAB_FOLDER_SCREENSHOT'):
                    assert win.grab().save(screenshot)
            win.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok).click()
            return win.result()
        with patch.object(QDialog, 'exec', exec_case):
            dialog._folder_fades_dialog()
        assert len(opened) == 2

    def assert_saved(expected):
        state = json.loads(synthetic_profile.read_text(encoding='utf-8'))
        hour = state['time_announcement']
        assert state['fades']['overlap'] == state['folder_fades'][0]['overlap'] == state['folder_fades'][0]['out'] == expected
        assert hour['fades']['overlap'] == 3.
        assert state['scheduler']['immediate_music_handoff_seconds'] == .27
        return hour['toks']

    try:
        d = m.AudioSettingsDialog(main)
        d.show()
        d.fade_fields['enabled'].setChecked(True)
        assert 'overlap' not in d.fade_fields
        check_zero_and_steps(d.fade_fields['out'])
        enter(d.fade_fields['out'], 'Fundido de salida (segundos)', .10, .15)
        assert not hasattr(d, 'time_advance') and not hasattr(d, 'handoff_seconds')
        assert all('Adelanto de la siguiente pista' not in field.accessibleName() for field in d.findChildren(QDoubleSpinBox))
        assert all(d._system_tabs.tabText(n) != 'Planificador' for n in range(d._system_tabs.count()))
        if screenshot := os.environ.get('SRB_LAB_LOCUCIONES_SCREENSHOT'):
            choose_panel(d.time_fade_fields['out'])
            assert d.grab().save(screenshot)
        if screenshot := os.environ.get('SRB_LAB_GLOBAL_SCREENSHOT'):
            choose_panel(d.fade_fields['out'])
            assert d.grab().save(screenshot)
        # Opening and accepting an old rule without changing its duration must
        # leave both raw keys recoverable for an older executable.
        edit_rule(d, .10, .10)
        assert (d.folder_fade_rules[0]['out'],d.folder_fade_rules[0]['overlap']) == (.10,.80)
        representative = str(music/'audio.wav')
        assert engine.fades_for(representative)['overlap'] == .10
        assert engine.fades_with_folder_rule({'overlap':.23})['out'] == .23
        assert engine.fades_with_folder_rule({'out':0.,'overlap':.8})['overlap'] == 0.
        assert engine.fades_with_folder_rule({'enabled':False,'out':.30})['enabled'] is False
        edit_rule(d, .10, .15)
        assert d.save_settings(engine) is not False
        d.close()
        original_signal = assert_saved(.15)
        outside = str(root / 'fuera.wav')
        assert engine.fade_settings['out'] == engine.fade_settings['overlap'] == .15
        assert engine.fades_for(outside)['overlap'] == .15
        for seconds in (1., 3.):
            engine.fade_settings.update(out=seconds, overlap=.10)
            assert engine.fades_for(outside)['overlap'] == seconds, seconds
        engine.fade_settings.update(out=.15, overlap=.15)
        reopened = m.AudioSettingsDialog(main)
        reopened.show()
        enter(reopened.fade_fields['out'], 'Fundido de salida (segundos)', .15, .10)
        edit_rule(reopened, .15, .10)
        assert reopened.save_settings(engine) is not False
        assert assert_saved(.10) == original_signal
        reopened.close()
        print('PASS controles visibles y teclado Qt: un solo valor global y por carpeta fija salida y solapamiento; 0,10 a 1,00 por flechas; 0,15 escrito guarda y restaura')
    finally:
        engine.shutdown()
        logging.shutdown()
