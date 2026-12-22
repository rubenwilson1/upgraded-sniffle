"""Keyboard and visible ordering fixture; no actual profile or broadcast."""
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtGui import QAccessible
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QComboBox, QDialog, QMessageBox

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

    automatic = ProgramaEnlatadoDialog(original=dlg.result_record)
    automatic.show()
    automatic.tabs.setCurrentIndex(2)
    automatic.folder_list.setCurrentRow(2)
    automatic.folder_list.setFocus(Qt.TabFocusReason)
    app.processEvents()
    assert automatic._folder_fallback.isActive()
    automatic._folder_fallback.start(400)  # exercise the same fallback if this CI filesystem misses a notification
    weekly = Path(d)/'lunes 1.mp3'
    fresh = Path(d)/'dropbox-sync.tmp'; fresh.write_bytes(b'contenido nuevo'); fresh.replace(weekly)
    prior_item = automatic.folder_list.item(2)
    (Path(d)/'lunes 2.mp3').rename(Path(d)/'lunes nuevo.mp3')
    for _ in range(40):
        if all(automatic.folder_list.item(i).data(Qt.UserRole)!='lunes 2.mp3'
               for i in range(automatic.folder_list.count())):
            break
        QTest.qWait(75)
    assert automatic.folder_list.item(2) is prior_item and automatic.folder_list.currentItem() is prior_item
    assert all('(no disponible)' not in automatic.folder_list.item(i).text() for i in range(automatic.folder_list.count()))
    assert automatic.folder_list.item(1).text()=='lunes nuevo.mp3'
    assert automatic._working_order==order_saved
    if os.environ.get('SRB_ENLATADOS_AUTO_REFRESH_SCREENSHOT'):
        assert automatic.grab().save(os.environ['SRB_ENLATADOS_AUTO_REFRESH_SCREENSHOT'])
    automatic.reject()
    assert not automatic._folder_fallback.isActive() and not automatic._folder_watcher.directories()
    print('PASS Enlatados refresco automatico: sin filas obsoletas y con el foco en el archivo que sigue',flush=True)

    reopen = ProgramaEnlatadoDialog(original=dlg.result_record,folder_monitor=automatic._folder_monitor)
    assert reopen.folder_list.item(1).text()=='lunes nuevo.mp3'
    reopen.accept()
    assert reopen.result_record['folder_order'][1]=='lunes nuevo.mp3'
    assert reopen.result_record['folder_order'][2]=='martes 1.mp3'
    print('PASS orden visible y persistente de lunes a viernes por teclado',flush=True)

    watched=Path(d)/'dropbox-temporal'; watched.mkdir()
    for name in ('viejo-a.mp3','viejo-b.mp3'):
        (watched/name).touch()
    rescan=ProgramaEnlatadoDialog(original=dict(dlg.result_record,folder=str(watched),folder_order=['viejo-b.mp3','viejo-a.mp3']))
    rescan.show(); rescan.tabs.setCurrentIndex(2);app.processEvents()
    rescan._folder_fallback.start(250)
    assert rescan.folder_list.count()==2
    for name in ('viejo-a.mp3','viejo-b.mp3'):
        (watched/name).unlink()
    for _ in range(32):
        if not rescan.folder_list.count(): break
        QTest.qWait(75)
    assert rescan.folder_list.count()==0 and rescan.folder_list.currentRow()==-1
    (watched/'nuevo-a.mp3').touch()
    for _ in range(32):
        if rescan.folder_list.count(): break
        QTest.qWait(75)
    assert rescan.folder_list.count()==1 and rescan.folder_list.item(0).data(Qt.UserRole)=='nuevo-a.mp3'
    assert rescan._working_order==['viejo-b.mp3','viejo-a.mp3']
    rescan.reject()
    print('PASS Enlatados carpeta vacía: se vacía la lista y reaparece contenido nuevo sin botón',flush=True)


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

    one = ProgramaEnlatadoDialog(original=dlg.result_record)
    one.show(); app.processEvents()
    def drive_single(child):
        child.show(); app.processEvents()
        combos = [box.accessibleName() for box in child.findChildren(QComboBox)]
        assert combos == ['Entrada del programa'], combos
        if os.environ.get('SRB_ENLATADOS_SINGLE_SOURCE_SCREENSHOT'):
            assert child.grab().save(os.environ['SRB_ENLATADOS_SINGLE_SOURCE_SCREENSHOT'])
        child.reject()
        return QDialog.Rejected
    with patch.object(QDialog,'exec',drive_single):
        one._configuration()
    one.podcast.setText('https://example.test/show.rss')
    with patch.object(QMessageBox,'warning') as warning:
        one.accept()
        assert 'una sola fuente' in warning.call_args.args[-1]
        assert not hasattr(one,'result_record')
    one._clear_folder()
    one.accept()
    assert not one.result_record['folder'] and one.result_record['podcast'] and weekly.exists()
    mixed = dict(dlg.result_record, files=[str(weekly)], source='folder')
    legacy = ProgramaEnlatadoDialog(original=mixed)
    legacy.show(); app.processEvents()
    def drive_legacy(child):
        source = next(box for box in child.findChildren(QComboBox) if box.accessibleName().startswith('Fuente activa'))
        assert source.currentData() == 'folder' and source.count() == 2
        child.accept()
        return QDialog.Accepted
    with patch.object(QDialog,'exec',drive_legacy):
        legacy._configuration()
    legacy.accept()
    assert legacy.result_record['source']=='folder' and legacy.result_record['files']==[str(weekly)]
    uncertain = ProgramaEnlatadoDialog(original=dict(mixed, source=''))
    with patch.object(QMessageBox,'warning') as warning:
        uncertain.accept()
        assert 'no elegirá otra' in warning.call_args.args[-1]
    print('PASS Enlatados fuente unica: sin selector redundante; perfiles antiguos sin cambio de fuente',flush=True)

    dated = ProgramaEnlatadoDialog(original=dlg.result_record)
    dated.show(); app.processEvents()
    def drive_dated(child,filename='martes 1.mp3'):
        child.show(); app.processEvents()
        from PySide6.QtWidgets import QLineEdit, QDialogButtonBox
        controls = {field.accessibleName():field for field in child.findChildren(QLineEdit)}
        day = controls['Día de emisión']; month = controls['Mes de emisión']; year = controls['Año (opcional) de emisión']
        day.setFocus(Qt.TabFocusReason)
        QTest.keyClicks(day,'14'); QTest.keyClick(day,Qt.Key_Tab)
        assert app.focusWidget() is month
        QTest.keyClicks(month,'12'); QTest.keyClick(month,Qt.Key_Tab)
        assert app.focusWidget() is year
        QTest.keyClick(year,Qt.Key_Tab)
        hour = app.focusWidget(); assert hour.accessibleName().startswith('Horas')
        QTest.keyClicks(hour,'19')
        picker = next(box for box in child.findChildren(QComboBox) if box.accessibleName()=='Archivo de este pase por fecha')
        index=picker.findData(filename)
        assert index>=0
        picker.setCurrentIndex(index)
        if os.environ.get('SRB_ENLATADOS_DATED_SCREENSHOT'):
            assert child.grab().save(os.environ['SRB_ENLATADOS_DATED_SCREENSHOT'])
        QTest.keyClick(child.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok),Qt.Key_Space)
        assert child.result()==QDialog.Accepted
        return child.result()
    with patch.object(QDialog,'exec',drive_dated):
        dated._edit_date_schedule()
    assert 'cada año' in dated.schedules.item(0).text()
    dated.accept()
    saved = dated.result_record['dated_schedule_groups'][0]
    assert saved['date']=='12-14' and saved['hours']=='19' and saved['folder_file']=='martes 1.mp3'
    assert dated.result_record['schedule_groups']==dlg.result_record['schedule_groups']
    assert 'cada año' in ProgramaEnlatadoDialog(original=dated.result_record).schedules.item(0).text()
    print('PASS Enlatados por fecha: dia, mes, teclado, anio opcional y archivo concreto',flush=True)

with tempfile.TemporaryDirectory(prefix='srb-enlatados-recursivo-') as d:
    from enlatados import media, next_folder_selection, selected_folder_audio
    root=Path(d)
    (root/'viernes'/'temporada').mkdir(parents=True)
    episode=root/'viernes'/'temporada'/'episodio.wav';episode.touch()
    previous=root/'raiz.wav';previous.touch()
    checked=ProgramaEnlatadoDialog(original=dict(id='nested',name='Subcarpetas',folder=d,folder_mode='ordered',folder_order=['raiz.wav']))
    checked.show();checked.tabs.setCurrentIndex(2);app.processEvents()
    listing=checked.folder_list
    assert listing.count()==2
    first=listing.item(0);listing.setCurrentItem(first);listing.setFocus(Qt.TabFocusReason)
    assert str(episode.parent) in {str(Path(path)) for path in checked._folder_watcher.directories()}
    (root/'viernes'/'otra').mkdir()
    new=root/'viernes'/'otra'/'episodio.wav';new.touch()
    for _ in range(36):
        if listing.count()==3:break
        QTest.qWait(45)
    assert listing.count()==3 and listing.currentItem() is first
    name=str(episode.relative_to(root))
    if os.environ.get('SRB_ENLATADOS_NESTED_SCREENSHOT'):
        assert checked.grab().save(os.environ['SRB_ENLATADOS_NESTED_SCREENSHOT'])
    with patch.object(QDialog,'exec',lambda child:drive_dated(child,name)):
        checked._edit_date_schedule()
    choice=next(listing.item(i) for i in range(listing.count()) if listing.item(i).data(Qt.UserRole)==name)
    listing.setCurrentItem(choice)
    assert checked.pick_next.isEnabled();QTest.keyClick(checked.pick_next,Qt.Key_Space)
    checked.accept()
    assert checked.result_record['folder_order']==['raiz.wav']
    token=next_folder_selection(checked.result_record)
    assert token and Path(selected_folder_audio(checked.result_record,token['file'])[1])==episode
    binding=checked.result_record['dated_schedule_groups'][0]
    assert binding['folder_file']==name
    assert Path(media(checked.result_record,binding)[0][1])==episode
    assert not checked._folder_watcher.directories()
    print('PASS Enlatados subcarpetas detección, refresco, selección y pase exacto',flush=True)
