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
from enlatados_ui import ProgramaEnlatadoDialog, ProgramasEnlatadosPanel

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
    order_saved = dlg.result_record['folder_order'][:]
    picker = ProgramaEnlatadoDialog(original=dlg.result_record)
    picker.show(); picker.tabs.setCurrentIndex(2); app.processEvents()
    picker.folder_list.setFocus(Qt.TabFocusReason)
    QTest.keyClick(picker.folder_list,Qt.Key_Down)
    assert picker.folder_list.currentRow()==1
    picker.pick_next.setFocus(Qt.TabFocusReason)
    QTest.keyClick(picker.pick_next,Qt.Key_Space)
    assert 'lunes 2.mp3' in picker.next_status.text()
    assert 'No corta' in QAccessible.queryAccessibleInterface(picker.pick_next).text(QAccessible.Text.Description)
    if os.environ.get('SRB_ENLATADOS_NEXT_SCREENSHOT'):
        assert picker.grab().save(os.environ['SRB_ENLATADOS_NEXT_SCREENSHOT'])
    picker.accept()
    assert 'next_folder_file' not in dlg.result_record
    assert dlg.enabled_box.isChecked() and 'enabled' not in dlg.result_record
    checkbox = ProgramaEnlatadoDialog(original=picker.result_record)
    checkbox.show(); app.processEvents()
    checkbox.enabled_box.setFocus(Qt.TabFocusReason)
    QTest.keyClick(checkbox.enabled_box,Qt.Key_Space)
    assert QAccessible.queryAccessibleInterface(checkbox.enabled_box).text(QAccessible.Text.Name)=='Programa enlatado activo'
    checkbox.accept()
    assert checkbox.result_record['enabled'] is False and checkbox.result_record['folder_order']==order_saved
    panel = ProgramasEnlatadosPanel(config={'programmes':[checkbox.result_record]})
    assert panel.listing.item(0).text().endswith('Desactivado')
    if os.environ.get('SRB_ENLATADOS_ENABLED_SCREENSHOT'):
        assert checkbox.grab().save(os.environ['SRB_ENLATADOS_ENABLED_SCREENSHOT'])
    resumed = ProgramaEnlatadoDialog(original=checkbox.result_record)
    resumed.enabled_box.setChecked(True); resumed.accept()
    assert 'enabled' not in resumed.result_record
    print('PASS Enlatados casilla activa: teclado, estado visible y orden intacto',flush=True)
    selection = picker.result_record['next_folder_file']
    assert selection['file'] == 'lunes 2.mp3' and picker.result_record['folder_order'] == order_saved
    consumed = ProgramaEnlatadoDialog(original=picker.result_record, consumed={'h':selection['token']})
    assert 'según el orden' in consumed.next_status.text()
    cancelled = ProgramaEnlatadoDialog(original=picker.result_record)
    cancelled.clear_next.click()
    cancelled.reject()
    assert picker.result_record['next_folder_file'] == selection
    print('PASS Enlatados próximo pase: botón accesible, cancelar y orden intacto',flush=True)

    (Path(d)/'lunes 2.mp3').unlink()
    reopen = ProgramaEnlatadoDialog(original=dlg.result_record)
    assert reopen.folder_list.item(1).text()=='lunes 2.mp3 (no disponible)'
    assert reopen.folder_list.item(2).text()=='martes 1.mp3'
    print('PASS orden visible y persistente de lunes a viernes por teclado',flush=True)

    rss = ProgramaEnlatadoDialog(original={'id':'r','name':'RSS de prueba','podcast':'https://example.test/show.rss'})
    rss.show()
    rss.tabs.setCurrentIndex(3)
    app.processEvents()
    control = rss.podcast_download
    assert not control.isChecked() and control.isEnabled()
    assert QAccessible.queryAccessibleInterface(control).text(QAccessible.Text.Name)==        'Descargar el episodio en vez de escucharlo en streaming'
    control.setFocus(Qt.TabFocusReason)
    QTest.keyClick(control,Qt.Key_Space)
    assert control.isChecked()
    if os.environ.get('SRB_ENLATADOS_RSS_SCREENSHOT'):
        assert rss.grab().save(os.environ['SRB_ENLATADOS_RSS_SCREENSHOT'])
    rss.accept()
    assert rss.result_record['podcast_download'] is True
    reopen_rss = ProgramaEnlatadoDialog(original=rss.result_record)
    assert reopen_rss.podcast_download.isChecked()
    reopen_rss.podcast_download.setChecked(False)
    reopen_rss.accept()
    assert 'podcast_download' not in reopen_rss.result_record
    print('PASS descarga RSS de Enlatados: casilla accesible y persistente por programa',flush=True)
