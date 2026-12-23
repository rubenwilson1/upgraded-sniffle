import os, sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from PySide6.QtGui import QAccessible
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QTabWidget
root=Path(sys.argv[1]).resolve(); png=sys.argv[2] if len(sys.argv)>2 else None
sys.path.insert(0,str(root))
with TemporaryDirectory() as tmp:
    os.environ.update(LOCALAPPDATA=tmp,APPDATA=tmp,SRB_MAIN_DATA_DIR=tmp)
    sys.argv[:]=[sys.argv[0],'--profile','PresenterTabLab']
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager,'_init_speech',lambda _:None):
        import main_app as m
    for method in ('_startup_services','_start_configured_remote_server','_start_remote_services','_check_updates'):
        setattr(m.RadioAutomationMainWindow,method,lambda *_,**__:None)
    m.sd.query_devices=lambda *_,**__:[]
    m.accessibility.speak_player=lambda *_,**__:None
    app=QApplication([])
    window=m.RadioAutomationMainWindow()
    for timer in ('_presenter_timer','_tone_timer','clock_timer'):
        getattr(window,timer).stop()
    m.encoder_manager.stop_auto_connect()
    d=m.AudioSettingsDialog(window)
    tabs=next(t for t in d.findChildren(QTabWidget) if t.indexOf(d.presenter_panel)>=0)
    other=next(t for t in d.findChildren(QTabWidget) if t.indexOf(tabs)>=0)
    def windows_witness(stage):
        if sys.platform != 'win32':
            return
        import uiautomation as uia
        tree = uia.ControlFromHandle(int(d.winId()))
        target = tree.TabItemControl(Name='Presentador automático', searchDepth=18)
        listing = tree.ListControl(Name='Locutores', searchDepth=18)
        assert target.Exists(1) and target.Name == 'Presentador automático', 'Windows UIA tab missing'
        assert listing.Exists(1) and listing.Name == 'Locutores', 'Windows UIA list missing'
        try:
            focus = uia.GetFocusedControl()
            focus_info = (focus.Name, focus.ControlTypeName, focus.ProcessId == os.getpid())
        except Exception as err:
            focus_info = (type(err).__name__, 'no foreground focus available', False)
        print('WINDOWS-UIA', stage, 'tab', (target.Name, target.ControlTypeName, target.HasKeyboardFocus),
              'list', (listing.Name, listing.ControlTypeName, listing.HasKeyboardFocus),
              'focus', focus_info, flush=True)
    other.setCurrentWidget(tabs); idx=tabs.indexOf(d.presenter_panel); tabs.setCurrentIndex(idx-1)
    d.resize(1220,720); d.show(); d.activateWindow(); tabs.tabBar().setFocus(); app.processEvents()
    QTest.keyClick(tabs.tabBar(), Qt.Key_Right); app.processEvents()
    assert tabs.currentIndex()==idx
    assert app.focusWidget() is tabs.tabBar()
    print('FOCUS select with Right: tab bar still focused',flush=True)
    windows_witness('arrow-select')
    QTest.keyClick(tabs.tabBar(), Qt.Key_Tab); app.processEvents()
    assert app.focusWidget() is d.presenter_panel.listing,repr(app.focusWidget())
    a_list=QAccessible.queryAccessibleInterface(app.focusWidget())
    assert a_list.role().name=='List' and a_list.text(QAccessible.Text.Name)=='Locutores'
    print('FOCUS after Tab: List',a_list.text(QAccessible.Text.Name),flush=True)
    windows_witness('tab-into-list')
    QTest.keyClick(d.presenter_panel.listing, Qt.Key_Tab, Qt.ShiftModifier); app.processEvents()
    assert app.focusWidget() is tabs.tabBar()
    windows_witness('backtab-to-tab-bar')
    tabs.setCurrentIndex(idx-1)
    QTest.mouseClick(tabs.tabBar(), Qt.LeftButton, pos=tabs.tabBar().tabRect(idx).center()); app.processEvents()
    assert tabs.currentIndex()==idx
    print('FOCUS after mouse click:', app.focusWidget().metaObject().className(), app.focusWidget().accessibleName(), flush=True)
    windows_witness('mouse-click-tab')
    bar=QAccessible.queryAccessibleInterface(tabs.tabBar()); idx=tabs.indexOf(d.presenter_panel)
    names=[(i,bar.child(i).role().name,bar.child(i).text(QAccessible.Text.Name)) for i in range(bar.childCount())]
    expected='Presentador automático'
    assert tabs.tabText(idx)==expected
    matches=[z for z in names if z[2]==expected and z[1]=='PageTab']; assert len(matches)==1,names
    assert bar.child(matches[0][0]).state().selected
    print(f"TAB-A11Y {root.name}: visible={tabs.tabText(idx)!r}; children={names}; inner-list={d.presenter_panel.listing.accessibleName()!r}",flush=True)
    if png:
        assert d.grab().save(png)
    d.reject(); window.audio_engine.shutdown()
