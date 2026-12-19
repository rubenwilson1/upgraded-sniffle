"""Check the real Settings selector across separate profile launches."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch

if len(sys.argv)==1:
    with tempfile.TemporaryDirectory(prefix='srb-ui-languages-',ignore_cleanup_errors=True) as root:
        env=dict(os.environ,LOCALAPPDATA=root,APPDATA=root,SRB_MAIN_DATA_DIR=root)
        for initial,decision in (('es','en'),('en','fr'),('fr','reject'),('fr','es'),('es','none')):
            run=subprocess.run([sys.executable,'-u',__file__,initial,decision],env=env,timeout=24,
                               capture_output=True,text=True,errors='replace')
            if run.returncode:
                raise AssertionError(run.stdout+run.stderr)
            print(run.stdout,flush=True,end='')
        print('PASS selector de idioma real: es/en/fr, reinicio, Cancelar y datos de emisión intactos',flush=True)
    sys.exit(0)

initial,decision=sys.argv[1:]
sys.argv[:]=[sys.argv[0],'--profile','IdiomasLab']
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import accessibility_manager
with patch.object(accessibility_manager.AccessibilityManager,'_init_speech',lambda *_:None):
    import main_app as m
sys.excepthook=sys.__excepthook__
from PySide6.QtCore import Qt
from PySide6.QtGui import QAccessible
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from stream_encoder import encoder_manager

for name in ('_startup_services','_start_configured_remote_server','_start_remote_services','_check_updates'):
    setattr(m.RadioAutomationMainWindow,name,lambda *_:None)
m.sd.query_devices=lambda *_,**__:[]
app=QApplication([]);window=m.RadioAutomationMainWindow();engine=window.audio_engine
for name in ('clock_timer','_presenter_timer','_tone_timer'):
    getattr(window,name).stop()
encoder_manager.stop_auto_connect();encoder_manager.encoders=[]
config=Path(m.CONFIG_JSON_PATH)
try:
    if not config.exists():
        assert initial=='es' and 'ui_language' not in engine.system_settings
        engine.scheduled_events=[dict(name='Programa único',action='Reproducir podcast (RSS)',param='https://example.test/rss',
            kind='Normal',priority='Alta',immediate=False,schedules=[dict(days=[0],time='14:00:00')])]
    prior=engine.scheduled_events[0].copy()
    assert prior['name']=='Programa único' and prior['action']=='Reproducir podcast (RSS)' and prior['priority']=='Alta'
    system,language,spoken= dict(es=('Sistema','Idioma','Configuración guardada correctamente'),
        en=('System','Language','Settings saved'),fr=('Système','Langue','Paramètres enregistrés'))[initial]
    stage=m.AudioSettingsDialog(window);stage.show();app.processEvents()
    assert stage.tabs.tabText(0)==system
    section=stage._system_tabs
    section.setCurrentIndex(1)
    assert section.tabText(1)==language
    box=stage.system_ui_language
    interface=QAccessible.queryAccessibleInterface(box)
    labels=[target.text(QAccessible.Text.Name).rstrip(': ') for target,kind in interface.relations()
            if kind & QAccessible.RelationFlag.Label]
    assert box.isVisible() and box.accessibleName()==language and language in labels,(initial,labels)
    assert interface.text(QAccessible.Text.Value)==box.currentText()
    assert box.currentData()==initial
    assert [(box.itemText(i),box.itemData(i)) for i in range(3)]==[('Español','es'),('English','en'),('Français','fr')]
    if initial=='en' and os.getenv('SRB_LANGUAGE_SHOT'):
        assert section.grab().save(os.environ['SRB_LANGUAGE_SHOT'])
    if decision=='reject':
        before=config.read_bytes()
        box.setFocus(Qt.TabFocusReason);QTest.keyClick(box,Qt.Key_Home)
        assert box.currentData()=='es'
        stage.reject()
        assert config.read_bytes()==before
    elif decision in ('es','en','fr'):
        box.setFocus(Qt.TabFocusReason);QTest.keyClick(box,Qt.Key_Home)
        for _ in range(box.findData(decision)): QTest.keyClick(box,Qt.Key_Down)
        assert box.currentData()==decision and box.accessibleName()==language
        with patch.object(m.accessibility,'speak_player') as speak:
            assert stage.save_settings(engine,playlist_items=[])
            assert any(call.args==(spoken,) for call in speak.call_args_list),speak.call_args_list
        data=json.loads(config.read_text(encoding='utf-8'))
        assert data['system']['ui_language']==decision
        assert engine.scheduled_events[0]==prior
        assert stage.tabs.tabText(0)==system
    else:
        stage.reject()
    print(f'PASS profile language {initial} / {decision}',flush=True)
finally:
    engine.shutdown()
