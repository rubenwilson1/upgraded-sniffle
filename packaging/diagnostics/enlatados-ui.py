"""Keyboard and visible ordering fixture; no actual profile or broadcast."""
import os
from pathlib import Path
import sys
import tempfile

from PySide6.QtCore import Qt
from PySide6.QtGui import QAccessible
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from enlatados_ui import ProgramaEnlatadoDialog

app = QApplication([])
week = ('lunes','martes','miércoles','jueves','viernes')
with tempfile.TemporaryDirectory(prefix='srb-enlatados-editor-') as d:
    names = [f'{day} {number}.mp3' for day in week for number in (1,2)]
    for name in names:
        (Path(d)/name).touch()
    dlg = ProgramaEnlatadoDialog(original={'id':'h','name':'H Show (ensayo)', 'folder':d,'folder_mode':'ordered'})
    dlg.show()
    dlg.tabs.setCurrentIndex(2)
    app.processEvents()
    assert [dlg.tabs.tabText(i) for i in range(4)] == ['Horarios','Archivos','Carpetas','Podcasts']
    table = dlg.folder_list
    assert table.item(0).data(Qt.UserRole)=='jueves 1.mp3'
    assert QAccessible.queryAccessibleInterface(table).text(QAccessible.Text.Name)=='Orden de los archivos de la carpeta'
    for index,name in enumerate(names):
        for current in range(index,table.count()):
            if table.item(current).data(Qt.UserRole)==name:
                table.setCurrentRow(current)
                break
        while table.currentRow()>index:
            dlg.move_up.setFocus(Qt.TabFocusReason)
            QTest.keyClick(dlg.move_up,Qt.Key_Space)
    assert [table.item(i).data(Qt.UserRole) for i in range(table.count())]==names
    table.setCurrentRow(0)
    dlg.move_down.setFocus(Qt.TabFocusReason)
    QTest.keyClick(dlg.move_down,Qt.Key_Space)
    assert table.item(0).data(Qt.UserRole)=='lunes 2.mp3'
    dlg.move_up.setFocus(Qt.TabFocusReason)
    QTest.keyClick(dlg.move_up,Qt.Key_Space)
    assert table.item(0).data(Qt.UserRole)=='lunes 1.mp3'
    dlg._refresh_inventory()
    assert [table.item(i).data(Qt.UserRole) for i in range(table.count())]==names
    if os.environ.get('SRB_UI_PROOF'):
        dlg.folder.setText('C:/Radio/Programas/H Show')
        assert dlg.grab().save(os.environ['SRB_UI_PROOF'])
        dlg.folder.setText(d)
    dlg.accept()
    (Path(d)/'lunes 2.mp3').unlink()
    reopen = ProgramaEnlatadoDialog(original=dlg.result_record)
    assert reopen.folder_list.item(1).text()=='lunes 2.mp3 (no disponible)'
    assert reopen.folder_list.item(2).text()=='martes 1.mp3'
    print('PASS orden visible y persistente de lunes a viernes por teclado',flush=True)
