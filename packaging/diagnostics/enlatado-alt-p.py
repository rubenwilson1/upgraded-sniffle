"""Isolated Alt+P Qt keyboard fixture, no production settings or outputs."""
import os
import base64
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch
import time
import math
import wave
from array import array
from PySide6.QtCore import QTimer,Qt
from PySide6.QtGui import QAction,QAccessible
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication,QComboBox,QDialogButtonBox,QInputDialog,QLineEdit

native_uia = '--windows-uia' in sys.argv

with tempfile.TemporaryDirectory(prefix='srb-enlatado-alt-p-',ignore_cleanup_errors=True) as tmp:
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
    os.environ.update(LOCALAPPDATA=tmp,APPDATA=tmp,SRB_MAIN_DATA_DIR=tmp)
    sys.argv[:]=[sys.argv[0],'--profile','AltPLab']
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager,'_init_speech',lambda *_:None):
        import main_app as m
    from stream_encoder import encoder_manager
    sys.excepthook=sys.__excepthook__
    for key in ('_startup_services','_start_configured_remote_server','_start_remote_services','_check_updates'):
        setattr(m.RadioAutomationMainWindow,key,lambda *_:None)
    m.sd.query_devices=lambda *a,**k:[]
    announcements=[]
    m.accessibility.speak_player=lambda text,**k:announcements.append(text)
    app=QApplication([]); w=m.RadioAutomationMainWindow(); e=w.audio_engine
    for key in ('clock_timer','_presenter_timer','_tone_timer'):
        getattr(w,key).stop()
    encoder_manager.stop_auto_connect();encoder_manager.encoders=[]
    from collections import deque
    sent=[]
    real_dispatch=w._execute_immediate_event
    w._execute_immediate_event=sent.append
    root=Path(tmp)
    path=root/'episode.wav'
    signal=array('h',(int(6000*math.sin(2*math.pi*431*n/44100)) for n in range(44100)))
    with wave.open(str(path),'wb') as output:
        output.setparams((1,2,44100,0,'NONE','not compressed'))
        output.writeframes(signal.tobytes())
    rows=[dict(id='one',name='Primero',source='files',files=[str(path)]),
          dict(id='two',name='Segundo',source='files',files=[str(path)])]
    e.system_settings['enlatados']=dict(programmes=rows,exclusions={})
    def programme(show,delay):
        return dict(name=show['name'],action='Reproducir Archivo de Audio...',param=str(path),kind='Normal',
                    wait_minutes=5,_queued_at=time.monotonic()-delay,_queued_wall=time.time()-delay,
                    _enlatado_show=show,_enlatado_stamp=m.native_clock.now())
    oldest,newer=programme(rows[0],2),programme(rows[1],1)
    unrelated=dict(name='Informativo',action='Reproducir Archivo de Audio...',param=str(path),kind='Normal',
                   wait_minutes=5,_informativo_due=True,_queued_at=time.monotonic()-3,_queued_wall=time.time()-3)
    w._pending_scheduled_events=deque([unrelated,newer])
    w._dtmf_events=deque([oldest])
    def shortcut(target):
        QTest.keyClick(target,Qt.Key_P,Qt.AltModifier)
        app.processEvents()
    def assert_no_dialog():
        assert app.activeModalWidget() is None
    try:
        w.show();w.activateWindow();QApplication.setActiveWindow(w);w.deck_principal_list.setFocus();QTest.qWait(30)
        assert w.isActiveWindow()
        enlatado, publicidad = w._mouse_pending_enlatados, w._mouse_pending_publicidad
        event_group = enlatado.parentWidget()
        row = [event_group.layout().itemAt(i).widget() for i in range(event_group.layout().count())]
        assert row[1].text() == 'Reproducir eventos pendientes' and row[2:4] == [enlatado, publicidad]
        assert all(b.isVisible() and b.isEnabled() and b.focusPolicy() == Qt.NoFocus for b in (enlatado, publicidad))
        assert all(not a.text().startswith('Lanzar programa enlatado en cola') for a in w.findChildren(QAction))
        parent_interface = QAccessible.queryAccessibleInterface(event_group)
        for control in (enlatado, publicidad):
            accessible = QAccessible.queryAccessibleInterface(control)
            assert accessible.state().invisible and accessible.state().offscreen and not accessible.state().focusable
            assert accessible.role()==QAccessible.Role.NoRole and not accessible.text(QAccessible.Text.Name)
            assert accessible.rect().isEmpty() and not accessible.actionInterface().actionNames()
            at = control.mapToGlobal(control.rect().center())
            hit = parent_interface.childAt(at.x(), at.y())
            assert hit is None or hit.object() is not control
        visible = [parent_interface.child(i).text(QAccessible.Text.Name) for i in range(parent_interface.childCount())
                   if not parent_interface.child(i).state().invisible]
        assert 'Reproducir eventos pendientes' in visible and all(control.text() not in visible for control in (enlatado, publicidad)),visible
        principal, jingles, aux = w.deck_principal_list, w.deck_sintonias_list, w.deck_auxiliar_list
        for key, modifier, sequence in ((Qt.Key_Tab, Qt.NoModifier, (jingles, aux, principal)),
                                        (Qt.Key_Backtab, Qt.ShiftModifier, (aux, jingles, principal))):
            for next_deck in sequence:
                QTest.keyClick(app.focusWidget(), key, modifier)
                assert app.focusWidget() is next_deck
        if native_uia:
            assert sys.platform == 'win32' and app.platformName() == 'windows'
            hwnd = int(w.winId())
            code = f"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes,WindowsBase
$window = [System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]{hwnd})
if ($null -eq $window) {{ throw 'No Qt window via native UI Automation' }}
$siblings = $window.FindAll([System.Windows.Automation.TreeScope]::Descendants,[System.Windows.Automation.Condition]::TrueCondition)
$names = @($siblings | ForEach-Object {{ $_.Current.Name }})
if ('Reproducir eventos pendientes' -notin $names) {{ throw 'Native UIA could not find positive control' }}
if ('Lanzar enlatado pendiente' -in $names -or 'Reproducir publicidad pendiente' -in $names) {{ throw 'Mouse-only action leaked into native UIA' }}
Write-Output 'PENDING-UIA-PASS: native Windows tree omits both mouse-only controls'
"""
            encoded = base64.b64encode(code.encode('utf-16le')).decode('ascii')
            uia = subprocess.Popen(['powershell.exe','-NoProfile','-NonInteractive','-EncodedCommand',encoded],
                                   stdout=subprocess.PIPE,stderr=subprocess.PIPE)
            until = time.monotonic()+17
            while uia.poll() is None and time.monotonic() < until:
                app.processEvents();time.sleep(.01)
            if uia.poll() is None:
                uia.kill()
            out, err = uia.communicate(timeout=4)
            assert uia.returncode == 0 and b'PENDING-UIA-PASS' in out,(out,err)
            print(out.decode('ascii',errors='replace').strip(),flush=True)
        screenshot = os.environ.get('SRB_PENDING_CONTROLS_SCREENSHOT')
        if screenshot:
            assert w.grab().save(screenshot)
        gestures=[]
        original_pending=w._run_first_pending
        try:
            w._run_first_pending=lambda **options: gestures.append(options)
            QTest.mouseClick(enlatado,Qt.LeftButton)
            QTest.mouseClick(publicidad,Qt.LeftButton)
            shortcut(principal)
            QTest.keyClick(principal,Qt.Key_P,Qt.ControlModifier | Qt.AltModifier)
            QTest.keyClick(principal,Qt.Key_P,Qt.ControlModifier | Qt.ShiftModifier)
            app.processEvents()
        finally:
            w._run_first_pending=original_pending
        assert gestures == [dict(require_focus=False,only_enlatados=True), dict(require_focus=False,only_publicidad=True),
                            dict(require_focus=False,only_enlatados=True), dict(require_focus=False,only_publicidad=True),
                            dict(require_focus=False)],gestures
        print('PENDING-MOUSE-PASS beside pending events, outside Tab and accessible roles; Alt+P, Ctrl+Alt+P and Ctrl+Shift+P preserved',flush=True)
        shortcut(w.deck_principal_list);assert_no_dialog()
        assert len(sent)==1 and sent[0]['name']=='Primero' and sent[0]['_manual_dispatch'],sent
        assert list(w._pending_scheduled_events)==[unrelated,newer] and not w._dtmf_events
        assert 'Lanzando programa enlatado: Primero' in announcements
        other=QLineEdit();other.show();other.activateWindow();other.setFocus();QTest.qWait(40)
        assert other.isActiveWindow() and not w.isActiveWindow()
        shortcut(other);assert len(sent)==1
        other.close();w.activateWindow();w.deck_principal_list.setFocus();QTest.qWait(20)
        w._pending_scheduled_events=deque([unrelated]);shortcut(w.deck_principal_list);assert_no_dialog()
        assert announcements[-1]=='No hay programas enlatados en cola' and list(w._pending_scheduled_events)==[unrelated]
        w._pending_scheduled_events=deque([newer]);w._execute_immediate_event=real_dispatch
        capture=[]
        class Sink:
            from threading import RLock
            _op_lock=RLock()
            id='enlatado-fixture';is_connected=True;processed=True;volume=100;auto_connect=False;send_metadata=False
            def send_audio(self,pcm,*args,**kwargs):capture.append(float(abs(pcm).max()))
            def disconnect(self,*args,**kwargs):pass
        sink=Sink();encoder_manager.encoders=[sink]
        encoder_manager.send_audio=lambda pcm,*a,**k:sink.send_audio(pcm)
        shortcut(w.deck_principal_list);assert_no_dialog()
        end=time.monotonic()+2.5
        while time.monotonic()<end and not any(value>.05 for value in capture):
            app.processEvents();time.sleep(.005)
        assert any(value>.05 for value in capture),capture
        assert 'Lanzando programa enlatado: Segundo' in announcements,announcements
        assert w._enlatados_next_consumed()=={}
        print('ALT-P-PASS sin selector; solo cola y ventana principal',flush=True)
        print('ALT-P-PCM',round(max(capture),4),flush=True)
    finally:
        encoder_manager.encoders=[]
        e.shutdown()
