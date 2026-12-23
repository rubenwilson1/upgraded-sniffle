import importlib.util, logging, os, sys, time
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from PySide6.QtGui import QAccessible
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QTabWidget
root=Path(sys.argv[1]).resolve(); png=sys.argv[2] if len(sys.argv)>2 else None
sys.path.insert(0,str(root))
with TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
    os.environ.update(LOCALAPPDATA=tmp,APPDATA=tmp,SRB_MAIN_DATA_DIR=tmp)
    sys.argv[:]=[sys.argv[0],'--profile','PresenterTabLab']
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager,'_init_speech',lambda _:None):
        import main_app as m
    sys.excepthook = sys.__excepthook__
    for method in ('_startup_services','_start_configured_remote_server','_start_remote_services','_check_updates'):
        setattr(m.RadioAutomationMainWindow,method,lambda *_,**__:None)
    m.sd.query_devices=lambda *_,**__:[]
    m.accessibility.speak_player=lambda *_,**__:None
    speech = None
    if sys.platform == 'win32' and os.environ.get('RUNNER_TEMP'):
        spec = importlib.util.spec_from_file_location('srb_nvda_lab', Path(__file__).with_name('nvda-speech-lab.py'))
        lab = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(lab)
        speech = lab.SpeechLab()
    app=QApplication([])
    window=m.RadioAutomationMainWindow()
    for timer in ('_presenter_timer','_tone_timer','clock_timer'):
        getattr(window,timer).stop()
    m.encoder_manager.stop_auto_connect()
    d=m.AudioSettingsDialog(window)
    tabs=next(t for t in d.findChildren(QTabWidget) if t.indexOf(d.presenter_panel)>=0)
    other=next(t for t in d.findChildren(QTabWidget) if t.indexOf(tabs)>=0)
    def windows_witness(stage, expected_tab, expected_list, expected_focus=None):
        if sys.platform != 'win32':
            return
        import threading
        import time
        hwnd = int(d.winId())
        data = []
        def read_uia():
            try:
                import uiautomation as uia
                with uia.UIAutomationInitializerInThread():
                    tree = uia.ControlFromHandle(hwnd)
                    target = tree.TabItemControl(Name=expected_tab, searchDepth=18)
                    listing = tree.ListControl(Name=expected_list, searchDepth=18)
                    yes_tab, yes_list = target.Exists(1), listing.Exists(1)
                    focus = uia.GetFocusedControl()
                    data.append((yes_tab, yes_list,
                                 (target.Name, target.ControlTypeName, target.HasKeyboardFocus) if yes_tab else None,
                                 (listing.Name, listing.ControlTypeName, listing.HasKeyboardFocus) if yes_list else None,
                                 (focus.Name, focus.ControlTypeName, focus.ProcessId == os.getpid())))
            except Exception as err:
                data.append((type(err).__name__, str(err)))
        worker = threading.Thread(target=read_uia, daemon=True)
        worker.start(); limit=time.monotonic()+7
        while worker.is_alive() and time.monotonic()<limit:
            app.processEvents(); worker.join(.01)
        print('WINDOWS-UIA', stage, expected_tab, data, flush=True)
        if expected_focus is not None:
            assert data and len(data[0])==5 and data[0][-1] == expected_focus, (stage,data,expected_focus)
        return bool(data and len(data[0]) == 5 and data[0][0] and data[0][1])
    other.setCurrentWidget(tabs)
    d.resize(1220,720); d.show(); d.activateWindow(); app.processEvents()
    measured = []
    for panel, expected_tab, expected_list in (
            (d.presenter_panel, 'Presentador automático', 'Locutores'),
            (d.auto_pisadores_panel, 'Pisadores automáticos', 'Perfiles de pisadores automáticos')):
        idx = tabs.indexOf(panel)
        tabs.setCurrentIndex(idx-1); tabs.tabBar().setFocus(); app.processEvents()
        QTest.keyClick(tabs.tabBar(), Qt.Key_Right); app.processEvents()
        assert tabs.currentIndex()==idx
        assert app.focusWidget() is tabs.tabBar()
        bar=QAccessible.queryAccessibleInterface(tabs.tabBar())
        names=[(i,bar.child(i).role().name,bar.child(i).text(QAccessible.Text.Name)) for i in range(bar.childCount())]
        assert tabs.tabText(idx)==expected_tab
        matches=[z for z in names if z[2]==expected_tab and z[1]=='PageTab']; assert len(matches)==1,names
        assert bar.child(matches[0][0]).state().selected
        print('FOCUS arrow: selected tab', expected_tab, flush=True)
        measured.append(windows_witness('arrow-select', expected_tab, expected_list))
        QTest.keyClick(tabs.tabBar(), Qt.Key_Tab); app.processEvents()
        assert app.focusWidget() is panel.listing, repr(app.focusWidget())
        a_list=QAccessible.queryAccessibleInterface(app.focusWidget())
        assert a_list.role().name=='List' and a_list.text(QAccessible.Text.Name)==expected_list
        print('FOCUS Tab: entered list',expected_list,flush=True)
        measured.append(windows_witness('tab-into-list', expected_tab, expected_list))
        QTest.keyClick(panel.listing, Qt.Key_Tab, Qt.ShiftModifier); app.processEvents()
        assert app.focusWidget() is tabs.tabBar()
        tabs.setCurrentIndex(idx-1)
        QTest.mouseClick(tabs.tabBar(), Qt.LeftButton, pos=tabs.tabBar().tabRect(idx).center()); app.processEvents()
        assert tabs.currentIndex()==idx
        print('FOCUS click:',app.focusWidget().metaObject().className(), app.focusWidget().accessibleName(),flush=True)
        measured.append(windows_witness('mouse-click-tab', expected_tab, expected_list))
        print('TAB-A11Y',expected_tab,expected_list,flush=True)
    for flags, expected_title, expected_list in (
            (Qt.ControlModifier | Qt.ShiftModifier, 'Presentador automático', 'Locutores'),
            (Qt.ControlModifier, 'Pisadores automáticos', 'Perfiles de pisadores automáticos')):
        source = tabs.currentWidget().listing
        source.setFocus(); app.processEvents()
        if speech:
            until = time.monotonic() + 1.0
            while time.monotonic() < until:
                app.processEvents(); time.sleep(.02)
            speech_start = speech.mark()
        QTest.keyClick(source, Qt.Key_Tab, flags); app.processEvents()
        assert tabs.tabText(tabs.currentIndex()) == expected_title
        assert app.focusWidget() is tabs.tabBar()
        print('CTRL-NAV tab announced:',expected_title,flush=True)
        measured.append(windows_witness('ctrl-tab-from-list',expected_title,expected_list,
                                        (expected_title,'TabItemControl',True)))
        if speech:
            speech.verify(speech_start, expected_title, excluded=expected_list)
            speech_start = speech.mark()
        QTest.keyClick(tabs.tabBar(),Qt.Key_Tab);app.processEvents()
        assert app.focusWidget() is tabs.currentWidget().listing
        measured.append(windows_witness('tab-after-ctrl-nav',expected_title,expected_list,
                                        (expected_list,'ListControl',True)))
        if speech:
            speech.verify(speech_start, expected_list)
    if sys.platform == 'win32':
        assert all(measured), measured
        print('WINDOWS-UIA coverage of both named elements:', measured, flush=True)
    if png:
        assert d.grab().save(png)
    d.reject(); window.audio_engine.shutdown(); logging.shutdown()
