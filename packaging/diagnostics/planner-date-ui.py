"""Drive the actual Planner dialogs and reload a date-only event."""
from datetime import datetime
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

from PySide6.QtCore import QDate, Qt
from PySide6.QtGui import QAccessible
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (QApplication, QCheckBox, QDateEdit, QDialog,
                               QDialogButtonBox, QLineEdit, QPushButton)

with tempfile.TemporaryDirectory(prefix='srb-planner-date-', ignore_cleanup_errors=True) as tmp:
    os.environ.update(LOCALAPPDATA=tmp, APPDATA=tmp, SRB_MAIN_DATA_DIR=tmp)
    sys.argv[:] = [sys.argv[0], '--profile', 'PlannerDatesLab']
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager, '_init_speech', lambda *_: None):
        import main_app as m
    from native_scheduler import due_events
    from stream_encoder import encoder_manager
    for name in ('_startup_services', '_start_configured_remote_server', '_start_remote_services', '_check_updates'):
        setattr(m.RadioAutomationMainWindow, name, lambda *_: None)
    m.sd.query_devices = lambda *_, **__: []
    app = QApplication([])
    window = m.RadioAutomationMainWindow(); engine = window.audio_engine
    for name in ('clock_timer', '_presenter_timer', '_tone_timer'):
        getattr(window, name).stop()
    encoder_manager.stop_auto_connect()
    encoder_manager.encoders = []
    original = dict(id='fixture', name='Pase de ensayo', action='Iniciar retransmisión',
                    param='https://example.test/audio', category='General', kind='Normal',
                    schedules=[dict(time='16:10:00', days=[0])])
    engine.scheduled_events = [original.copy()]
    planner = m.RadioScheduler(engine, window)
    screenshots = os.environ.get('SRB_PLANNER_DATES_SHOT')

    def push(dialog, prefix):
        return next(b for b in dialog.findChildren(QPushButton) if b.text().startswith(prefix))

    def tab_to(dialog, button):
        for _ in range(26):
            if button.hasFocus():
                break
            QTest.keyClick(dialog.focusWidget() or dialog, Qt.Key_Tab)
        assert button.hasFocus(), button.text()
        accessible = QAccessible.queryAccessibleInterface(button)
        assert accessible.role() == QAccessible.Role.Button
        assert accessible.text(QAccessible.Text.Name).startswith('Fechas de emisión')
        assert 'todos los horarios' in accessible.text(QAccessible.Text.Description)
        QTest.keyClick(button, Qt.Key_Space)

    def edit(mode, date=(2026,12,25)):
        def drive(dialog):
            dialog.show(); app.processEvents(); title = dialog.windowTitle()
            box = dialog.findChild(QDialogButtonBox, options=Qt.FindDirectChildrenOnly)
            approve = True
            if title == 'Editar evento':
                push(dialog, 'Configuración del evento...').click()
                approve = mode != 'cancel-event'
            elif title == 'Configuración del evento':
                push(dialog, 'Gestionar horarios...').click()
                push(dialog, 'Aceptar configuración').click()
                return dialog.result()
            elif title == 'Gestionar horarios del evento':
                dates = push(dialog, 'Fechas de emisión...')
                if mode == 'from-manager':
                    tab_to(dialog, dates)
                    assert '1 fecha;' in dates.text()
                    assert 'Por fechas de emisión' in dialog.findChild(m.MarkableList).item(0).text()
                else:
                    push(dialog, 'Editar horario').click()
                    if mode == 'cancel-hour':
                        assert 'Sin fechas específicas' in dates.text()
                    else:
                        assert '1 fecha;' in dates.text()
                    if screenshots and mode == 'save':
                        assert dialog.grab().save(screenshots + '-gestor.png')
                approve = mode != 'cancel-manager'
            elif title == 'Editar horario':
                days = dialog.findChildren(QCheckBox)
                assert len(days) == 7
                for field in days:
                    field.setChecked(False)
                date_button = push(dialog, 'Fechas de emisión...')
                tab_to(dialog, date_button)
                assert '1 fecha;' in date_button.text()
                if screenshots and mode == 'save':
                    assert dialog.grab().save(screenshots + '-horario.png')
                approve = mode != 'cancel-hour'
            elif title == 'Fechas de emisión':
                field = dialog.findChild(QDateEdit)
                assert QAccessible.queryAccessibleInterface(field).text(QAccessible.Text.Name).startswith('Fecha de emisión')
                field.setDate(QDate(*date)); push(dialog, 'Añadir fecha').click()
                assert dialog.findChild(m.MarkableList).count() == 1
            else:
                raise AssertionError(title)
            box.button(QDialogButtonBox.Ok if approve else QDialogButtonBox.Cancel).click()
            return dialog.result()
        with patch.object(QDialog, 'exec', drive):
            planner._add_event_dialog(0)
        return engine.scheduled_events[0]
    try:
        for mode in ('cancel-hour', 'cancel-manager', 'cancel-event', 'from-manager'):
            event = edit(mode)
            assert event.get('emission_dates',[]) == (['2026-12-25'] if mode == 'from-manager' else []), (mode,event)
            assert event['schedules'] == original['schedules'], (mode,event)
            engine.scheduled_events = [original.copy()]
        assert edit('save')['schedules'] == [dict(time='16:10:00', days=[])]
        m.ConfigManager.load(engine)
        saved = engine.scheduled_events[0]
        assert saved['emission_dates'] == ['2026-12-25']
        assert due_events([saved], datetime(2026,12,25,16,10)) == [saved]
        assert due_events([saved], datetime(2026,12,28,16,10)) == []
        print('PASS fechas Planificador: gestor, editor, teclado, cancelación y fecha sin días tras recarga',flush=True)
    finally:
        engine.shutdown()
