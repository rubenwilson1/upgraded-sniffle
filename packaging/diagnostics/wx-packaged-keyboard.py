"""Exercise both frozen processes with keyboard on a disposable Windows desktop."""
import json
import ctypes
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from pywinauto import Desktop
from pywinauto.keyboard import send_keys


def until(check, label, limit=15):
    deadline = time.monotonic() + limit
    last = None
    while time.monotonic() < deadline:
        try:
            if result := check():
                return result
        except Exception as exc:
            last = exc
        time.sleep(.15)
    raise AssertionError(f'{label}: {last}')


def main(folder):
    folder = Path(folder).resolve()
    native, host = folder/'srb_wx_event_editor.exe', folder/'ServiciosRadioBroadcaster.exe'
    assert native.is_file() and host.is_file()
    with tempfile.TemporaryDirectory(prefix='srb-wx-frozen-test-') as tmp:
        root = Path(tmp)
        profile = root/'local/ServiciosRadioBroadcaster/perfiles/wx-editor-ensayo'
        profile.mkdir(parents=True)
        roaming = root/'roaming'; roaming.mkdir()
        config = profile/'radio_config.json'
        fixture = dict(id='wx-fixture',name='Evento de ejemplo',category='General',action='Reproducir Archivo de Audio...',param='never-play.wav',time='14:25:32',times=['14:25:32','18:55:00'],days=[0,6],schedules=[dict(time='14:25:32',days=[0]),dict(time='18:55:00',days=[6])],disabled=True,immediate=False,custom_unknown={'keep':1})
        config.write_text(json.dumps(dict(system=dict(playlist_autoplay=False,development_updates=False),scheduler=dict(paused=True,events=[fixture]))),encoding='utf-8')
        env = dict(os.environ,LOCALAPPDATA=str(root/'local'),APPDATA=str(roaming))
        env.pop('QT_QPA_PLATFORM',None)
        app = subprocess.Popen([str(host),'--profile','wx-editor-ensayo'],cwd=folder,env=env)
        try:
            desk=Desktop(backend='win32'); uia=Desktop(backend='uia')
            def titled(prefix,process=None):
                return next((w for w in desk.windows(process=process,visible_only=True) if w.window_text().startswith(prefix)),None)
            w=until(lambda:titled('Servicios Radio Broadcaster - Perfil:',app.pid),'frozen host startup',35)
            w.set_focus()
            send_keys('{F2}',pause=.07)
            planner=until(lambda:titled('Planificador de Eventos',app.pid),'F2 opens existing planner')
            def wx():
                found=titled('Editar nombre y categor')
                return found if found and found.process_id()!=app.pid else None
            def only_existing_focus():
                active=ctypes.windll.user32.GetForegroundWindow()
                if active!=planner.handle: return False
                controls=uia.window(handle=planner.handle).descendants()
                return next((c for c in controls if c.element_info.name=='Eventos programados' and c.element_info.element.CurrentHasKeyboardFocus),None)
            raw=config.read_bytes()
            send_keys('%w',pause=.12)
            modal=until(wx,'Alt+W opens native editor')
            assert ctypes.windll.user32.GetForegroundWindow()==modal.handle,'wx editor not foreground'
            send_keys('{ESC}',pause=.10)
            until(only_existing_focus,'Escape returns actual keyboard focus to the event list')
            assert config.read_bytes()==raw,'Cancel changed profile'
            send_keys('%w',pause=.12)
            modal=until(wx,'Alt+W reopens editor')
            assert ctypes.windll.user32.GetForegroundWindow()==modal.handle
            send_keys('^aEvento wx guardado{ENTER}',with_spaces=True,pause=.065)
            until(only_existing_focus,'Save returns actual keyboard focus to the event list')
            data=json.loads(config.read_text(encoding='utf-8'))
            assert data['scheduler']['events']==[dict(fixture,name='Evento wx guardado')],data['scheduler']['events']
            print('PASS PACKAGED WX: F2, Alt+W, native wx foreground, Escape and Save return to focused Events list. Profile data preserved.',flush=True)
        finally:
            app.terminate()
            app.wait(timeout=10)

if __name__=='__main__':
    main(sys.argv[1])
