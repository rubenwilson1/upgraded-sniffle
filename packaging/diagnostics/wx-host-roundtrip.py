import os,sys,json,copy,subprocess
from pathlib import Path
from types import SimpleNamespace
from PySide6.QtWidgets import QApplication,QPushButton,QMessageBox
from PySide6.QtCore import QTimer
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import main_app as m, wx_event_trial as bridge
assert m.PROFILE_NAME==bridge.PROFILE
m.accessibility.speak_player=lambda *a,**kw:None
errors=[]
QMessageBox.warning=lambda *a:errors.append(str(a[-1]))
QMessageBox.information=lambda *a:errors.append(str(a[-1]))
path=Path(m.CONFIG_JSON_PATH)
orig=dict(id='fixture',name='Boletín inicial',category='General',action='Reproducir Archivo de Audio...',param='never-run.wav',time='14:25:32',times=['14:25:32','18:55:00'],days=[0,6],schedules=[dict(time='14:25:32',days=[0]),dict(time='18:55:00',days=[6])],disabled=True,immediate=True,block=True,custom_unknown={'keep':1})
app=QApplication([]); real=m.RadioAutomationMainWindow();engine=real.audio_engine;engine.scheduled_events=[copy.deepcopy(orig)];engine.scheduler_paused=True;engine.event_categories=['General']; dialog=m.RadioScheduler(engine,real)
assert dialog.list_events.count()==1
assert any('wxWidgets' in b.text() for b in dialog.findChildren(QPushButton))
with_guard=bridge.edit_event
bridge.edit_event=lambda p,e,l:with_guard(p,e,l,supervised=True)
dialog._edit_event_wx_trial()
assert errors==[],errors
expected=dict(orig,name='Edición wx verificada');assert engine.scheduled_events==[expected],engine.scheduled_events
saved=json.loads(path.read_text(encoding='utf-8'));assert saved['scheduler']['events']==[expected];assert saved['scheduler']['paused'] is True
reopened=m.RadioScheduler(engine,real);assert 'Edición wx verificada' in reopened.list_events.item(0).text()
dialog=reopened
# Failed save must roll memory back and leave disk identical.
old_save=m.ConfigManager.save; raw=path.read_bytes();m.ConfigManager.save=lambda *a,**k:False;bridge.edit_event=lambda *a,**k:dict(name='No se debe guardar',category='Nueva');dialog._edit_event_wx_trial();assert path.read_bytes()==raw and engine.scheduled_events==[expected] and engine.event_categories==['General'];m.ConfigManager.save=old_save
# Cancel returns without writing.
bridge.edit_event=lambda *a,**k:None;dialog._edit_event_wx_trial();assert path.read_bytes()==raw and engine.scheduled_events==[expected]
assert len(errors)==1 and 'No se pudo guardar' in errors[0],errors
engine.shutdown();print('PASS: Qt planner → wx subprocess → persisted profile → reopen; cancel and save error preserve data.')
