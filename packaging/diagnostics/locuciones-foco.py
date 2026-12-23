import os, sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from PySide6.QtGui import QAccessible
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QTabWidget
root=Path(__file__).resolve().parents[2]; png=os.environ.get("SRB_PRESENTER_TEST_SCREENSHOT")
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
    other.setCurrentWidget(tabs)
    d.resize(1220,720); d.show(); d.activateWindow(); app.processEvents()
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
        QTest.keyClick(tabs.tabBar(), Qt.Key_Tab); app.processEvents()
        assert app.focusWidget() is panel.listing, repr(app.focusWidget())
        a_list=QAccessible.queryAccessibleInterface(app.focusWidget())
        assert a_list.role().name=='List' and a_list.text(QAccessible.Text.Name)==expected_list
        print('FOCUS Tab: entered list',expected_list,flush=True)
        QTest.keyClick(panel.listing, Qt.Key_Tab, Qt.ShiftModifier); app.processEvents()
        assert app.focusWidget() is tabs.tabBar()
        tabs.setCurrentIndex(idx-1)
        QTest.mouseClick(tabs.tabBar(), Qt.LeftButton, pos=tabs.tabBar().tabRect(idx).center()); app.processEvents()
        assert tabs.currentIndex()==idx
        print('FOCUS click:',app.focusWidget().metaObject().className(), app.focusWidget().accessibleName(),flush=True)
        print('TAB-A11Y',expected_tab,expected_list,flush=True)
    for flags in (Qt.ControlModifier|Qt.ShiftModifier,Qt.ControlModifier):
        curr=tabs.currentWidget()
        curr.listing.setFocus(); app.processEvents()
        QTest.keyClick(curr.listing,Qt.Key_Tab,flags); app.processEvents()
        focused=app.focusWidget(); iface=QAccessible.queryAccessibleInterface(focused)
        expected=tabs.tabText(tabs.currentIndex())
        assert focused is tabs.tabBar() and iface.text(QAccessible.Text.Name)==expected, (
            expected,iface.role().name,iface.text(QAccessible.Text.Name))
        print('CTRL-NAV tab announced:',expected,flush=True)
        QTest.keyClick(tabs.tabBar(),Qt.Key_Tab);app.processEvents()
        assert app.focusWidget() is tabs.currentWidget().listing
        print('NEXT TAB enters list:',app.focusWidget().accessibleName(),flush=True)
    if png:
        assert d.grab().save(png)
    d.reject(); window.audio_engine.shutdown()
