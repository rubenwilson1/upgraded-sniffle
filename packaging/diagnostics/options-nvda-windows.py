"""Read real NVDA speech on a hosted, off-air Windows desktop with synthetic fixtures."""
import os
from pathlib import Path
import sys
import tempfile
import time
from unittest.mock import patch
import traceback
import threading

from PySide6.QtCore import Qt,QTimer
from PySide6.QtGui import QAccessible
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication,QDialog
from nvda_speech_lab import contains,speech_since,verify

assert sys.platform=='win32' and os.environ.get('RUNNER_ENVIRONMENT')=='github-hosted'
root,log=map(lambda name:Path(name).resolve(),sys.argv[1:])
assert log.is_file()
sys.path.insert(0,str(root))

def wait(app,seconds):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        app.processEvents();time.sleep(.012)

with tempfile.TemporaryDirectory(prefix='srb-nvda-options-profile-',ignore_cleanup_errors=True) as tmp:
    os.environ.update(LOCALAPPDATA=tmp,APPDATA=tmp,SRB_MAIN_DATA_DIR=tmp)
    sys.argv[:]=[sys.argv[0],'--profile','NvdaOptionsLab']
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager,'_init_speech',lambda _:None):
        import main_app as m
    sys.excepthook=sys.__excepthook__
    for name in ('_startup_services','_start_configured_remote_server','_start_remote_services','_check_updates'):
        setattr(m.RadioAutomationMainWindow,name,lambda *args,**kwargs:None)
    m.sd.query_devices=lambda *a,**kw:[]
    m.accessibility.speak_player=lambda *a,**kw:None # Do not inject the expected words through the app.
    m.accessibility._init_speech()
    app=QApplication([]);QAccessible.setActive(True); forms=m.AccessibleForms(app);app.installEventFilter(forms)
    w=m.RadioAutomationMainWindow();m.encoder_manager.stop_auto_connect()
    for name in ('_presenter_timer','_tone_timer','clock_timer','_update_timer'):
        getattr(w,name).stop()
    w.show();w.activateWindow();wait(app,.7)
    assert w.isActiveWindow(),'Hosted runner must expose an active Windows desktop'
    errors=[]
    def witness(dlg):
        import uiautomation as uia
        result=[]; hwnd=int(dlg.winId())
        def observe():
            try:
                with uia.UIAutomationInitializerInThread():
                    window=uia.ControlFromHandle(hwnd)
                    focus=uia.GetFocusedControl()
                    result.append((window.Name,focus.Name,focus.ControlTypeName,focus.ProcessId))
            except Exception as exc:
                result.append((type(exc).__name__,str(exc)))
        t=threading.Thread(target=observe,daemon=True);t.start()
        until=time.monotonic()+4
        while t.is_alive() and time.monotonic()<until:wait(app,.02)
        assert result and len(result[0])==4 and result[0][3]==os.getpid(),result
        print('WINDOWS-UIA-FOCUS',result[0][:3],flush=True)
    def await_spoken(start,expected,required=True):
        cutoff=time.monotonic()+(8 if required else 3)
        while time.monotonic()<cutoff and not any(contains(line,expected) for line in speech_since(log,start)[0]):
            wait(app,.08)
        return verify(log,start,expected,required=required)
    def heard(start, expected, dlg, required=True):
        witness(dlg)
        return await_spoken(start,expected,required)
    def navigation():
        dlg=app.activeModalWidget()
        try:
            assert isinstance(dlg,m.AudioSettingsDialog) and dlg.isActiveWindow()
            wait(app,.9)
            assert dlg.property('srbAccessibleFormsPrepared')
            title_heard=heard(opened,dlg.windowTitle(),dlg,required=False)
            print('NVDA-OPTIONS-TITLE',title_heard,flush=True)
            top=dlg.tabs; bar=top.tabBar();bar.setFocus(); wait(app,.7)
            assert app.focusWidget() is bar and top.tabText(top.currentIndex())=='Sistema'
            mark=log.stat().st_size
            QTest.keyClick(bar,Qt.Key_Right);wait(app,.8)
            assert top.tabText(top.currentIndex())=='Audio' and app.focusWidget() is bar
            heard(mark,'Audio',dlg)
            mark=log.stat().st_size
            QTest.keyClick(bar,Qt.Key_Tab);wait(app,.8)
            audio_tabs=top.currentWidget(); focus=app.focusWidget()
            assert focus is audio_tabs.tabBar() and audio_tabs.tabText(audio_tabs.currentIndex())=='Entradas'
            heard(mark,'Entradas',dlg)
            audio_bar=QAccessible.queryAccessibleInterface(focus)
            assert audio_bar and audio_bar.text(QAccessible.Text.Name)=='Apartados de Audio'
            mark=log.stat().st_size
            QTest.keyClick(focus,Qt.Key_Right);wait(app,.8)
            assert audio_tabs.tabText(audio_tabs.currentIndex())=='Salidas'
            heard(mark,'Salidas',dlg)
            mark=log.stat().st_size
            QTest.keyClick(focus,Qt.Key_Left);wait(app,.8)
            heard(mark,'Entradas',dlg)
            mark=log.stat().st_size
            QTest.keyClick(focus,Qt.Key_Tab);wait(app,.8)
            focus=app.focusWidget();assert focus is audio_tabs.currentWidget().tabBar()
            heard(mark,'Micrófonos',dlg)
            QTest.keyClick(focus,Qt.Key_Escape);wait(app,.5)
            assert not dlg.isVisible()
            print('NVDA-OPTIONS-PASS: Configuración / Audio / Entradas / Salidas / Micrófonos; Escape cerró',flush=True)
        except BaseException as exc:
            errors.append(exc);traceback.print_exc()
        finally:
            if isinstance(dlg,QDialog) and dlg.isVisible():dlg.reject()
    try:
        lib=m.accessibility._nvda
        if lib is not None:
            check=lib.nvdaController_testIfRunning()
            print('NVDA-RPC-CONTROL-STATUS',check,flush=True)
            if check==0:
                mark=log.stat().st_size
                phrase='Comprobación del banco de voz'
                assert lib.nvdaController_speakText(phrase)==0
                await_spoken(mark,phrase)
        opened=log.stat().st_size
        QTimer.singleShot(150,navigation)
        w._open_settings()
        if errors:raise errors[0]
        assert not app.activeModalWidget()
    finally:
        w.audio_engine.shutdown()
