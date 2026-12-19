"""Exercise the real Settings managers without opening a station profile."""
from copy import deepcopy
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

from PySide6.QtCore import Qt,QTimer
from PySide6.QtGui import QAccessible
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication,QDialogButtonBox,QPushButton,QSpinBox,QTabWidget

with tempfile.TemporaryDirectory(prefix='srb-hourly-managers-',ignore_cleanup_errors=True) as tmp:
    os.environ.update(LOCALAPPDATA=tmp,APPDATA=tmp,SRB_MAIN_DATA_DIR=tmp)
    sys.argv[:]=[sys.argv[0],'--profile','HorarioLab']
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager,'_init_speech',lambda *_:None):
        import main_app as m
    sys.excepthook=sys.__excepthook__
    from stream_encoder import encoder_manager
    for name in ('_startup_services','_start_configured_remote_server','_start_remote_services','_check_updates'):
        setattr(m.RadioAutomationMainWindow,name,lambda *_:None)
    m.sd.query_devices=lambda *_,**__:[]
    app=QApplication([]);window=m.RadioAutomationMainWindow();engine=window.audio_engine
    for name in ('clock_timer','_presenter_timer','_tone_timer'):
        getattr(window,name).stop()
    encoder_manager.stop_auto_connect();encoder_manager.encoders=[]
    path=Path(tmp)
    engine.time_announcement_folder=str(path/'locuciones')
    engine.manual_time_folder=str(path/'locuciones manuales')
    engine.time_announcement_format=12
    engine.automatic_time_minutes=[0,15]
    engine.automatic_time_exclusions=[dict(name='Navidad', enabled=True, days=[], annual_dates=['12-25'])]
    engine.time_fades.update({'in':1.2,'out':.7,'overlap':.1})
    engine.toks_settings.update(half=False,hour=True,enabled=True,volume=42,
                                previous_fade_duration=3.2,fade_stop=True,
                                exclusions=[dict(name='Anual',enabled=True,days=[],annual_dates=['12-31'])],
                                fades={'in':.3,'out':.6})
    original_tocks=deepcopy(engine.toks_settings)
    original_rules=deepcopy(engine.automatic_time_exclusions)
    m.audio_config.ducking_attenuation_pct=28
    m.audio_config.ducking_voice_enabled=True
    m.audio_config.ducking_voice_sources=['mic_1']
    def go_to(dialog,panel):
        general=next(n for n in range(dialog.tabs.count()) if dialog.tabs.tabText(n)=='Locuciones')
        dialog.tabs.setCurrentIndex(general)
        dialog.tabs.currentWidget().setCurrentWidget(panel)
        app.processEvents()
    def name(widget):
        return QAccessible.queryAccessibleInterface(widget).text(QAccessible.Text.Name)
    def press(panel,caption):
        button=next(b for b in panel.findChildren(QPushButton) if b.text()==caption)
        button.setFocus(Qt.TabFocusReason)
        QTest.keyClick(button,Qt.Key_Space)
    try:
        stage=m.AudioSettingsDialog(window);stage.show()
        hourly,tocks=stage.hourly_manager,stage.tocks_manager
        go_to(stage,hourly)
        assert [hourly.tabs.tabText(i) for i in range(hourly.tabs.count())]==['Horarios','Archivos','Fundidos']
        assert name(stage.hourly_minutes)=='Minutos de las locuciones automáticas'
        assert [stage.hourly_minutes.item(i).data(Qt.UserRole) for i in range(2)]==[0,15]
        assert hourly.status.text()=='Exclusiones activas: 1.'
        if os.getenv('SRB_HOURLY_MANAGER_SHOT'): assert hourly.grab().save(os.environ['SRB_HOURLY_MANAGER_SHOT'])
        def edit_minute():
            modal=app.activeModalWidget()
            spin=modal.findChild(QSpinBox)
            spin.setFocus(Qt.TabFocusReason);spin.selectAll();QTest.keyClicks(spin,'30')
            assert name(spin)=='Minuto de cada hora (0 a 59)'
            box=modal.findChild(QDialogButtonBox)
            QTest.mouseClick(box.button(QDialogButtonBox.Ok),Qt.LeftButton)
        QTimer.singleShot(35,edit_minute)
        press(hourly,'Añadir')
        assert stage.auto_minutes==[0,15,30]
        assert engine.automatic_time_minutes==[0,15]
        stage.hourly_minutes.setCurrentRow(1)
        press(hourly,'Quitar')
        assert stage.auto_minutes==[0,30]
        assert stage.time_ann_format.currentData()==12
        assert stage.txt_time_ann_dir.text()==engine.time_announcement_folder
        assert stage.manual_time_dir.text()==engine.manual_time_folder
        assert abs(stage.time_advance.value()-.1)<1e-6
        go_to(stage,tocks)
        assert name(stage.tocks_schedule)=='Pases actuales de tocks horarios'
        assert stage.tocks_schedule.item(0).text().endswith('(desactivado)')
        assert stage.tocks_schedule.item(1).text().endswith('(activo)')
        assert tocks.status.text()=='Exclusiones activas: 1.'
        if os.getenv('SRB_TOCKS_MANAGER_SHOT'): assert tocks.grab().save(os.environ['SRB_TOCKS_MANAGER_SHOT'])
        stage.toks_enabled.setFocus(Qt.TabFocusReason);QTest.keyClick(stage.toks_enabled,Qt.Key_Space)
        assert not stage.toks_previous_duration.isEnabled()
        assert engine.toks_settings==original_tocks # changes are staged
        QTest.keyClick(stage.toks_enabled,Qt.Key_Space)
        assert stage.toks_previous_duration.isEnabled()
        base_tabs=[stage.tabs.tabText(i) for i in range(stage.tabs.count())]
        assert 'Ducking' not in base_tabs
        stage.tabs.setCurrentIndex(base_tabs.index('Audio'))
        audio_tabs=stage.tabs.currentWidget()
        assert isinstance(audio_tabs,QTabWidget) and name(audio_tabs)=='Apartados de Audio'
        audio_tabs.setCurrentIndex(1)
        audio_tabs.tabBar().setFocus(Qt.TabFocusReason)
        QTest.keyClick(audio_tabs.tabBar(),Qt.Key_Right)
        assert audio_tabs.tabText(audio_tabs.currentIndex())=='Ducking'
        assert stage.spin_duck_val.isVisible() and name(stage.spin_duck_val)=='Nivel de música con atenuador activo'
        assert stage.spin_duck_val.value()==28 and stage.duck_voice_enabled.isChecked()
        if os.getenv('SRB_DUCKING_MANAGER_SHOT'): assert audio_tabs.grab().save(os.environ['SRB_DUCKING_MANAGER_SHOT'])
        stage.spin_duck_val.setFocus(Qt.TabFocusReason);stage.spin_duck_val.selectAll()
        QTest.keyClicks(stage.spin_duck_val,'37');QTest.keyClick(stage.spin_duck_val,Qt.Key_Tab)
        assert m.audio_config.ducking_attenuation_pct==28  # commit is explicit
        stage.save_settings(engine,playlist_items=[])
        assert m.audio_config.ducking_attenuation_pct==37
        assert m.audio_config.ducking_voice_enabled and m.audio_config.ducking_voice_sources==['mic_1']
        assert engine.automatic_time_minutes==[0,30]
        assert engine.toks_settings==original_tocks
        assert engine.automatic_time_exclusions==original_rules
        assert abs(engine.time_fades['overlap']-.1)<1e-6
        stage.close()
        reopened=m.AudioSettingsDialog(window)
        assert [reopened.hourly_minutes.item(i).data(Qt.UserRole) for i in range(2)]==[0,30]
        assert reopened.spin_duck_val.value()==37
        print('PASS Ducking dentro de Audio: teclado, controles y persistencia',flush=True)
        reopened.reject()
        assert engine.automatic_time_minutes==[0,30] and engine.toks_settings==original_tocks
        print('PASS gestores horarios Qt: diseño por apartados, teclado y configuración original preservada',flush=True)
    finally:
        engine.shutdown()
