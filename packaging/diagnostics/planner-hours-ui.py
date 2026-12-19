"""Planner modal editing and native schedule proof in a disposable profile."""
from datetime import datetime
import json
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtGui import QAccessible
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication,QDialog,QDialogButtonBox,QPushButton

with tempfile.TemporaryDirectory(prefix='srb-planner-hours-',ignore_cleanup_errors=True) as tmp:
    os.environ.update(LOCALAPPDATA=tmp,APPDATA=tmp,SRB_MAIN_DATA_DIR=tmp)
    sys.argv[:]=[sys.argv[0],'--profile','PlannerHoursLab']
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager,'_init_speech',lambda *_:None):
        import main_app as m
    sys.excepthook=sys.__excepthook__
    from stream_encoder import encoder_manager
    from planner_schedule_hours import INACTIVE_KEY
    from native_scheduler import due_events, _due_events_py, HAS_NATIVE
    for name in ('_startup_services','_start_configured_remote_server','_start_remote_services','_check_updates'):
        setattr(m.RadioAutomationMainWindow,name,lambda *_:None)
    m.sd.query_devices=lambda *_,**__:[]
    app=QApplication([]);window=m.RadioAutomationMainWindow();engine=window.audio_engine
    for name in ('clock_timer','_presenter_timer','_tone_timer'):
        getattr(window,name).stop()
    encoder_manager.stop_auto_connect();encoder_manager.encoders=[]
    rules=[dict(time=f'{hour:02d}:10:00', days=[0], planner_position=slot) for hour,slot in ((15,2),(16,3),(17,4))]
    original=dict(id='prueba',name='Pase de ensayo',action='Reproducir podcast (RSS)',param='https://example.test/programa.rss',
                  category='General',kind='Normal',schedules=rules)
    engine.scheduled_events=[original.copy()]
    planner=m.RadioScheduler(engine,window)
    shots=os.getenv('SRB_PLANNER_HOURS_SHOT')
    def push(dialog,text):
        return next(button for button in dialog.findChildren(QPushButton) if button.text()==text)
    def check_due(event,hours):
        for hour in (15,16,17):
            stamp=datetime(2026,12,14,hour,10)
            assert due_events([event],stamp)==_due_events_py([event],stamp,[stamp])==([event] if hour in hours else []),(hour,event)
    def edit(mode,commit=True):
        def drive(dialog):
            dialog.show(); app.processEvents()
            title=dialog.windowTitle()
            if title=='Editar evento':
                push(dialog,'Configuración del evento...').click()
                box=dialog.findChild(QDialogButtonBox,options=Qt.FindDirectChildrenOnly)
                box.button(QDialogButtonBox.Ok if commit else QDialogButtonBox.Cancel).click()
            elif title=='Configuración del evento':
                button=next(b for b in dialog.findChildren(QPushButton) if b.text().startswith('Gestionar horarios...'))
                button.click()
                push(dialog,'Aceptar configuración').click()
            elif title=='Gestionar horarios del evento':
                listing=dialog.findChild(m.MarkableList)
                assert QAccessible.queryAccessibleInterface(listing).text(QAccessible.Text.Name)=='Horarios del evento'
                slots=(0,2) if mode=='pause-two' else (1,) if mode=='pause-last' else (0,1,2)
                for slot in slots:
                    listing.setCurrentRow(slot);listing.setFocus(Qt.TabFocusReason)
                    QTest.keyClick(listing,Qt.Key_Space)
                action='Activar horario' if mode=='activate-all' else 'Desactivar horario'
                button=push(dialog,action);button.setFocus(Qt.TabFocusReason);QTest.keyClick(button,Qt.Key_Space)
                for slot in slots:
                    item=listing.item(slot)
                    state='Activo' if mode=='activate-all' else 'Desactivado'
                    assert item.text().startswith(state+' - '),item.text()
                    assert f'Posición {slot+2}' in item.text(),item.text()
                    assert item.checkState()==Qt.Checked
                if shots and mode=='pause-two' and commit:
                    assert dialog.grab().save(shots)
                box=dialog.findChild(QDialogButtonBox,options=Qt.FindDirectChildrenOnly)
                box.button(QDialogButtonBox.Ok).click()
            else:
                raise AssertionError(title)
            return dialog.result()
        with patch.object(QDialog,'exec',drive):
            planner._add_event_dialog(0)
        return engine.scheduled_events[0]
    try:
        assert HAS_NATIVE
        check_due(original,[15,16,17])
        assert edit('pause-two',False)==original
        mixed=edit('pause-two')
        assert mixed['schedules']==[rules[1]] and mixed[INACTIVE_KEY]==[rules[0],rules[2]],mixed
        assert mixed['times']==['16:10:00'] and mixed['time']=='16:10:00'
        assert not mixed['disabled']
        check_due(mixed,[16])
        all_off=edit('pause-last')
        assert all_off['schedules']==all_off['times']==all_off['days']==[] and all_off['time']=='' and not all_off['disabled'],all_off
        assert all_off[INACTIVE_KEY]==rules
        check_due(all_off,[])
        # Reload through the real profile storage before restoring every pass.
        saved=json.loads(Path(m.CONFIG_JSON_PATH).read_text(encoding='utf-8'))
        assert saved['scheduler']['events'][0][INACTIVE_KEY]==rules
        m.ConfigManager.load(engine)
        assert engine.scheduled_events[0][INACTIVE_KEY]==rules
        restored=edit('activate-all')
        assert restored['schedules']==rules and INACTIVE_KEY not in restored,restored
        check_due(restored,[15,16,17])
        print('PASS horas Planificador: teclado, cancelar, memoria, motor nativo y restauración con posiciones',flush=True)
    finally:
        engine.shutdown()
