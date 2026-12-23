"""Exercise the saved profile with the source loader or exact installed modules."""
import datetime as dt
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch
step, fixture = sys.argv[1:]
root = Path(fixture).resolve(strict=True)
assert step in ('seed','update','rollback','forward')
os.environ.update(LOCALAPPDATA=str(root), APPDATA=str(root), SRB_MAIN_DATA_DIR=str(root))
sys.argv[:] = [sys.argv[0], '--profile', 'RecordingCompatLab']
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from PySide6.QtWidgets import QApplication
import accessibility_manager
with patch.object(accessibility_manager.AccessibilityManager, '_init_speech', lambda self: None):
    import main_app as m
from recording_schedule import SETTINGS_KEY, occurrences, settings
app=QApplication([])
engine=m.MultiDeckAudioEngine()
if step in ('seed','rollback'):
    assert not hasattr(m, 'RECORDING_ACTIONS_KEY')
else:
    assert m.RECORDING_ACTIONS_KEY == 'automatic_recording_actions'
profile=root/'roundtrip.json'
action_key='automatic_recording_actions'
legacy=dict(enabled=True, windows=[dict(name='Horario de prueba', start='23:30', end='00:15', days=[0]), dict(name='Continua de prueba', start='12:00',end='06:00',start_date='2026-12-24',end_date='2026-12-26')])
actions=[dict(name='Programa de prueba', action='start', times=['09:00','09:30'], days=[0], dates=[], active=True, group_id='programa-01'), dict(name='Programa de prueba', action='stop', times=['09:25','09:55'], days=[], dates=['2026-12-21'], active=True, group_id='programa-01')]
try:
    if step=='seed':
        engine.system_settings[SETTINGS_KEY]=legacy
    else:
        assert m.ConfigManager.load(engine,path=str(profile))==['[SILENCIO: 1]']
        assert engine.system_settings[SETTINGS_KEY]==legacy
        for stamp in ('2026-12-22T00:05','2026-12-25T13:00'):
            assert occurrences(dt.datetime.fromisoformat(stamp), settings(legacy)['windows'])
        if step in ('rollback','forward'):
            assert engine.system_settings[action_key]==actions
        if step=='update':
            from recording_schedule_ui import RecordingSchedulePanel
            panel=RecordingSchedulePanel(None, engine.system_settings[SETTINGS_KEY], actions)
            assert panel.value()==settings(legacy)
            engine.system_settings[action_key]=panel.action_value()
        elif step=='forward':
            from recording_schedule_ui import RecordingSchedulePanel
            panel=RecordingSchedulePanel(None, engine.system_settings[SETTINGS_KEY],engine.system_settings[action_key])
            assert panel.action_value()==actions and panel.value()==settings(legacy)
    assert m.ConfigManager.save(engine,playlist_items=['[SILENCIO: 1]'],path=str(profile))
    raw=json.loads(profile.read_text())['system']
    assert raw[SETTINGS_KEY]==legacy
    assert raw.get(action_key)==(None if step=='seed' else actions)
    print('PASS RECORDING PROFILE',step,flush=True)
finally:
    engine.shutdown()
