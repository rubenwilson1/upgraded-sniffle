"""Exercise the real UI and profile persistence without starting external services."""
import copy
import json
import logging
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

with tempfile.TemporaryDirectory(prefix='srb-informativo-ui-', ignore_cleanup_errors=True) as root:
    here = Path(root)
    os.environ.update(LOCALAPPDATA=root, APPDATA=root, SRB_MAIN_DATA_DIR=root)
    sys.argv[:] = [sys.argv[0], '--profile', 'InformativoLab']
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager, '_init_speech', lambda self: None):
        import main_app as m
    sys.excepthook = sys.__excepthook__
    m.sd.query_devices = lambda *_, **__: []
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QMessageBox, QPushButton
    from PySide6.QtGui import QAccessible
    from informativo_ui import AUDIO, RSS, FOLDER, ROT, BulletinDialog
    from publicidad_ui import Table
    from stream_encoder import encoder_manager
    for key in ('_startup_services', '_start_configured_remote_server', '_start_remote_services', '_check_updates'):
        setattr(m.RadioAutomationMainWindow, key, lambda *_, **__: None)
    app = QApplication([])
    window = m.RadioAutomationMainWindow()
    engine = window.audio_engine
    window._presenter_timer.stop()
    window.clock_timer.stop()
    window._tone_timer.stop()
    encoder_manager.stop_auto_connect()
    encoder_manager.encoders = []
    original = dict(id='fixture-1', name='Pase existente', action='Reproducir Archivo de Audio...',
                    param=str(here/'original.m3u'), priority='Alta', kind='Normal',
                    schedules=[dict(time='11:00', days=[0,1], planner_position=2)])
    engine.scheduled_events = [copy.deepcopy(original)]

    def button(widget, label):
        return next(b for b in widget.findChildren(QPushButton) if b.text() == label)

    def open_editor():
        editor = m.AudioSettingsDialog(window)
        editor.tabs.setCurrentIndex(next(i for i in range(editor.tabs.count()) if editor.tabs.tabText(i)=='Locuciones'))
        editor.locuciones_tabs.setCurrentIndex(next(i for i in range(editor.locuciones_tabs.count()) if editor.locuciones_tabs.tabText(i)=='Informativo'))
        editor.resize(890, 670)
        editor.show()
        app.processEvents()
        return editor

    render_dir = os.environ.get('SRB_INFORMATIVO_SCREENSHOTS')
    (here / 'carpeta').mkdir()
    cases = ((FOLDER, here / 'carpeta', 'getExistingDirectory', 'Examinar carpeta…', 'Examinar carpeta…'),
             (ROT, here / 'actualidad.rot', 'getOpenFileName', 'Examinar .rot…', 'Examinar archivo de rotación (.rot)…'))
    for kind, selected, picker, label, accessible_label in cases:
        editor = BulletinDialog(window)
        editor.kind.setCurrentIndex(editor.kind.findData(kind))
        editor.show()
        app.processEvents()
        browse = button(editor, label)
        assert QAccessible.queryAccessibleInterface(browse).text(QAccessible.Text.Name) == accessible_label
        result = str(selected) if kind == FOLDER else (str(selected), 'Archivos de rotación (*.rot)')
        with patch.object(QFileDialog, picker, return_value=result) as choose:
            browse.click()
            choose.assert_called_once()
            if kind == ROT:
                assert '*.rot' in choose.call_args.args[-1]
        editor.name.setText('Informativo de prueba')
        editor.rows = [dict(time='14:00:00', days=[0])]
        if render_dir and kind == FOLDER:
            editor.grab().save(str(Path(render_dir)/'informativo-fuentes-carpeta.png'))
        if render_dir and kind == ROT:
            editor.grab().save(str(Path(render_dir)/'informativo-fuentes-rot.png'))
        editor._accept_bulletin()
        assert editor.result() == QDialog.Accepted
        event = editor.result_event
        assert event['action'] == AUDIO and event['param'] == str(selected)
        assert event['_informativo_source_kind'] == kind
        reopened = BulletinDialog(window, event)
        assert reopened.kind.currentData() == kind and reopened.source.text() == str(selected)
        old = dict(event)
        old.pop('_informativo_source_kind')
        assert BulletinDialog(window, old).kind.currentData() == (ROT if kind == ROT else AUDIO)
    rss_dialog = BulletinDialog(window, dict(action=RSS, param='https://example.invalid/rss', podcast_download=True,
                                              schedules=[dict(time='14:00:00', days=[0])]))
    assert rss_dialog.kind.currentData() == RSS and rss_dialog.download.isChecked()
    stage = open_editor()
    try:
        assert QAccessible.queryAccessibleInterface(stage._informativo_list).text(QAccessible.Text.Name)=='Informativos y pases configurados'
        assert not any(b.text().startswith('Trasladar desde el Planificador') for b in stage.findChildren(QPushButton))
        assert not any(b.text().startswith('Devolver al Planificador') for b in stage.findChildren(QPushButton))
        def drive_schedule(dialog):
            assert isinstance(dialog, Table)
            for key, value in dict(hours='14,15', minutes='00', seconds='02').items():
                dialog.fields[key].setText(value)
            dialog._validate()
            return dialog.result()
        def drive_add(dialog):
            dialog.show()
            app.processEvents()
            assert [dialog.kind.itemText(i) for i in range(dialog.kind.count())] == [
                'Archivo de audio o lista M3U', 'Podcast (RSS)', 'Carpeta (una pista al azar)', 'Archivo de rotación (.rot)']
            assert QAccessible.queryAccessibleInterface(dialog.source).text(QAccessible.Text.Name)=='Ruta o dirección del informativo'
            dialog.name.setText('Boletín de prueba')
            dialog.source.setText(str(here/'nuevo.m3u'))
            with patch.object(Table, 'exec', drive_schedule):
                button(dialog, 'Añadir horario…').click()
            dialog.immediate.setChecked(True)
            assert dialog.times.count()==2
            if render_dir:
                dialog.grab().save(str(Path(render_dir)/'informativo-editor-536.png'))
            dialog._accept_bulletin()
            return dialog.result()
        with patch.object(BulletinDialog, 'exec', drive_add):
            button(stage, 'Añadir informativo…').click()
        assert not engine.informativo_events and len(stage._informativo_draft)==1
        if render_dir:
            assert stage.grab().save(str(Path(render_dir)/'informativo-gestor-sin-traslado.png'))
        with patch.object(m.ConfigManager, 'save', return_value=False), patch.object(QMessageBox, 'warning', return_value=0):
            assert not stage.save_settings(engine, window._get_playlist_items())
        assert not engine.informativo_events and engine.scheduled_events==[original]
        assert stage.save_settings(engine, window._get_playlist_items())
        data = json.loads(Path(m.CONFIG_JSON_PATH).read_text(encoding='utf-8'))
        assert [ev['name'] for ev in data['informativo']]==['Boletín de prueba']
        assert [r['time'] for r in data['informativo'][0]['schedules']]==['14:00:02','15:00:02']
        assert engine.scheduled_events==[original] and not window.list_tracks.count()
        stage.close()
        # A historical transfer must keep its active bulletin and disabled
        # original. Removing the two buttons must not move or enable anything.
        engine.scheduled_events,engine.informativo_events = m.informativo.staged_transfer(
            engine.scheduled_events,engine.informativo_events,0,original)
        legacy_planner=copy.deepcopy(engine.scheduled_events)
        legacy_news=copy.deepcopy(engine.informativo_events)
        stage = open_editor()
        assert not any(b.text().startswith(('Trasladar desde el Planificador','Devolver al Planificador'))
                       for b in stage.findChildren(QPushButton))
        if render_dir:
            stage.grab().save(str(Path(render_dir)/'informativo-sin-traslado-ni-devolucion.png'))
        assert stage.save_settings(engine, window._get_playlist_items())
        assert engine.scheduled_events==legacy_planner and engine.informativo_events==legacy_news
        assert engine.scheduled_events[0]['disabled'] and not engine.informativo_events[-1].get('disabled')
        print('PASS Informativo real Qt: añadir, pases, sin traslado ni devolución, guardado y datos anteriores intactos', flush=True)
    finally:
        stage.close()
        encoder_manager.encoders=[]
        try:
            engine.shutdown()
        finally:
            logger=logging.getLogger()
            for handler in tuple(logger.handlers):
                filename=getattr(handler, 'baseFilename', None)
                if filename and Path(filename).resolve().is_relative_to(here):
                    logger.removeHandler(handler); handler.close()
