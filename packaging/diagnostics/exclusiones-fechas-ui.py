"""Exercise digit entry, legacy rules, and date application in an isolated profile."""
from datetime import datetime
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtGui import QAccessible
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication,QComboBox,QDialog,QDialogButtonBox,QLineEdit,QMessageBox,QPushButton

with tempfile.TemporaryDirectory(prefix='srb-regla-fecha-',ignore_cleanup_errors=True) as tmp:
    os.environ.update(LOCALAPPDATA=tmp,APPDATA=tmp,SRB_MAIN_DATA_DIR=tmp)
    sys.argv[:]=[sys.argv[0],'--profile','ExclusionesLab']
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager,'_init_speech',lambda self: None):
        import main_app as m
    sys.excepthook=sys.__excepthook__
    from programme_exclusions import ExclusionsDialog,ScopedRuleDialog,excluded,make_config
    from stream_encoder import encoder_manager
    for key in ('_startup_services','_start_configured_remote_server','_start_remote_services','_check_updates'):
        setattr(m.RadioAutomationMainWindow,key,lambda *_,**__:None)
    m.sd.query_devices=lambda *_,**__:[]
    app=QApplication([])
    window=m.RadioAutomationMainWindow()
    engine=window.audio_engine
    window._presenter_timer.stop()
    window.clock_timer.stop()
    window._tone_timer.stop()
    encoder_manager.stop_auto_connect()
    encoder_manager.encoders=[]
    def button(parent,text):
        return next(b for b in parent.findChildren(QPushButton) if b.text()==text)
    def fill(parent,numbers):
        parent.show()
        app.processEvents()
        for label,value in zip(('Día','Mes','Año (opcional)'),numbers):
            field=next(f for f in parent.findChildren(QLineEdit) if f.accessibleName()==label)
            assert field.isVisible() and QAccessible.queryAccessibleInterface(field).text(QAccessible.Text.Name)==label
            field.setFocus(Qt.TabFocusReason)
            field.selectAll()
            QTest.keyClicks(field,value)
        app.processEvents()
    try:
        stage=m.AudioSettingsDialog(window)
        shell=ExclusionsDialog(stage,'Informativo',{'dates':['2026-12-23','2026-12-24']})
        assert len(shell.rules)==2 and all(len(rule['dates'])==1 for rule in shell.rules)
        shell._validate()
        assert shell.result_config is shell.original
        rule=ScopedRuleDialog(shell,{},date_fields=True)
        rule.scope.setCurrentIndex(1)
        fill(rule,('25','12'))
        image=os.environ.get('SRB_EXCLUSION_SCREENSHOT')
        if image:
            assert rule.grab().save(image)
        assert rule._row()['annual_dates']==['12-25']
        fill(rule,('25','12','2026'))
        assert rule._row()['dates']==['2026-12-25']
        fill(rule,('31','02'))
        with patch.object(QMessageBox,'warning',return_value=0) as warned:
            rule._validate()
        assert warned.call_count==1 and rule.result()!=QDialog.Accepted
        rule.close()
        for toks in (False,True):
            records=[]
            def outer(dialog):
                def edit(editor):
                    scope=next(f for f in editor.findChildren(QComboBox) if f.accessibleName()=='Aplicar exclusión a')
                    scope.setCurrentIndex(1)
                    fill(editor,('25','12'))
                    editor.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok).click()
                    return editor.result()
                with patch.object(QDialog,'exec',edit):
                    button(dialog,'Añadir regla').click()
                dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok).click()
                return dialog.result()
            with patch.object(QDialog,'exec',outer),patch.object(QMessageBox,'question',return_value=QMessageBox.Yes):
                stage._manage_time_exclusions(records,toks)
            assert records[0]['annual_dates']==['12-25'] and records[0]['days']==[]
            assert m.native_scheduler.rules_match_at(records,datetime(2028,12,25,9,29))==records
            assert not m.native_scheduler.rules_match_at(records,datetime(2028,12,24,9,29))
        annual=make_config({},[{'annual_dates':['12-25'],'hours':None}])
        engine.presenter_settings['exclusions']=annual
        assert window._presenter_date_excluded(datetime(2029,12,25,9))
        assert not window._presenter_date_excluded(datetime(2029,12,24,9))
        assert any(b.text()=='Gestionar exclusiones del Presentador' for b in stage.presenter_panel.findChildren(QPushButton))
        assert excluded(datetime(2045,12,25,9),annual)
        print('PASS exclusiones anuales: campos de teclado, año opcional, fecha única, reglas anteriores, locuciones, tocks y Presentador',flush=True)
    finally:
        encoder_manager.encoders=[]
        engine.shutdown()
