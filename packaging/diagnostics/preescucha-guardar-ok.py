"""Real Options OK persists independent preview choices; temp profile, no playback device."""
import json
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch
from PySide6.QtCore import Qt,QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication,QDialogButtonBox,QPushButton,QTabWidget,QDoubleSpinBox

with tempfile.TemporaryDirectory(prefix='srb-preview-ok-',ignore_cleanup_errors=True) as tmp:
    os.environ.update(LOCALAPPDATA=tmp,APPDATA=tmp,SRB_MAIN_DATA_DIR=tmp)
    sys.argv[:]=[sys.argv[0],'--profile','PreviewOkLab']
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager,'_init_speech',lambda *_:None):
        import main_app as m
    from processor_preview import read_output_settings
    from agc import read_agc_settings
    from stream_encoder import encoder_manager
    sys.excepthook=sys.__excepthook__
    for key in ('_startup_services','_start_configured_remote_server','_start_remote_services','_check_updates'):
        setattr(m.RadioAutomationMainWindow,key,lambda *_:None)
    m.sd.query_devices=lambda *a,**k:[]
    spoken=[];m.accessibility.speak_player=lambda text,**kwargs:spoken.append(text)
    app=QApplication([]);w=m.RadioAutomationMainWindow();engine=w.audio_engine
    for key in ('clock_timer','_presenter_timer','_tone_timer'):
        getattr(w,key).stop()
    encoder_manager.stop_auto_connect();encoder_manager.encoders=[]
    paths=[Path(w._processor_preview_store()),w._processor_ceiling_store(),Path(w._agc_store())]
    key_a,key_b='processor_preview_enabled','agc_preview_enabled'
    failures=[]
    def controls(d):
        audio=next(d.tabs.widget(i) for i in range(d.tabs.count()) if d.tabs.tabText(i)=='Audio')
        fx=next(audio.widget(i) for i in range(audio.count()) if audio.tabText(i)=='Servicios de Radio Procesor')
        return audio,fx,d._processor_dialog.preview_toggle,d._agc_preview_check
    def direct_buttons(d):
        return next(b for b in d.findChildren(QDialogButtonBox,options=Qt.FindDirectChildrenOnly)
                    if b.button(QDialogButtonBox.Ok))
    def interact():
        d=app.activeModalWidget()
        try:
            assert isinstance(d,m.AudioSettingsDialog)
            audio,fx,proc,agc=controls(d)
            assert not proc.isChecked() and not agc.isChecked()
            assert not [b.text() for b in fx.findChildren(QPushButton) if 'Guardar ajustes' in b.text().replace('&','')]
            d.tabs.setCurrentWidget(audio);audio.setCurrentWidget(fx);fx.setCurrentIndex(0)
            proc.setFocus();QTest.keyClick(proc,Qt.Key_Space)
            d._processor_dialog.rows[-1][1].setValue(5.5)
            app.processEvents()
            if os.getenv('SRB_PROC_EQ_SHOT'):assert fx.grab().save(os.environ['SRB_PROC_EQ_SHOT'])
            fx.setCurrentIndex(2);agc.setFocus();QTest.keyClick(agc,Qt.Key_Space)
            objective=next(field for field in fx.currentWidget().findChildren(QDoubleSpinBox)
                           if 'objetivo' in field.accessibleName())
            objective.setValue(-10.)
            app.processEvents()
            if os.getenv('SRB_PROC_AGC_SHOT'):assert fx.grab().save(os.environ['SRB_PROC_AGC_SHOT'])
            assert proc.isChecked() and agc.isChecked()
            assert not engine.system_settings.get(key_a) and not engine.system_settings.get(key_b)
            QTest.mouseClick(direct_buttons(d).button(QDialogButtonBox.Ok),Qt.LeftButton)
        except BaseException as exc:
            failures.append(exc)
            if d:d.reject()
    try:
        w.show();w.activateWindow();QTimer.singleShot(75,interact)
        w._open_settings()
        assert not failures,failures
        profile=json.loads(Path(m.CONFIG_JSON_PATH).read_text(encoding='utf8'))
        assert profile['system'][key_a] is True and profile['system'][key_b] is True
        assert read_output_settings(*paths[:2])['gain']==5.5
        assert read_agc_settings(paths[2])['target_db']==-10.
        engine.system_settings.pop(key_a,None);engine.system_settings.pop(key_b,None)
        m.ConfigManager.load(engine)
        reopened=m.AudioSettingsDialog(w)
        _,_,proc,agc=controls(reopened)
        assert proc.isChecked() and agc.isChecked()
        proc.setChecked(False);agc.setChecked(False);reopened.reject()
        assert engine.system_settings[key_a] is True and engine.system_settings[key_b] is True
        reopened=m.AudioSettingsDialog(w);_,_,proc,agc=controls(reopened)
        proc.setChecked(False);agc.setChecked(False)
        assert reopened.save_settings(engine,playlist_items=[])
        profile=json.loads(Path(m.CONFIG_JSON_PATH).read_text(encoding='utf8'))
        assert profile['system'][key_a] is False and profile['system'][key_b] is False
        print('PREVIEW-OK-PASS EQ/AGC guardados, casillas sí/no, cancelar sin cambios, sin botón aparte',flush=True)
    finally:
        engine.shutdown()
