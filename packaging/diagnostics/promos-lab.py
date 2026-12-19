"""Prueba del gestor y del audio de Promos con perfil y PCM sintéticos."""
import datetime as dt
from pcm_handoff_fit import handoff_fit, verified_disjoint_handoff
import json
import logging
import os
from pathlib import Path
import sys
import tempfile
import threading
import shutil
import time
from unittest.mock import patch

scenario = sys.argv[1] if len(sys.argv) == 2 else 'inmediato'
assert scenario in ('inmediato', 'retardado', 'excluido', 'caducado', 'hora', 'gestor', 'carpeta', 'rotacion','anual-vigente','anual-fuera')
with tempfile.TemporaryDirectory(prefix='srb-promos-lab-', ignore_cleanup_errors=True) as tmp:
    root = Path(tmp)
    os.environ.update(LOCALAPPDATA=tmp, APPDATA=tmp, SRB_MAIN_DATA_DIR=tmp)
    sys.argv[:] = [sys.argv[0], '--profile', 'PromosLab']
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager, '_init_speech', lambda self: None):
        import main_app as m
    sys.excepthook = sys.__excepthook__
    import native_mixer
    import numpy as np
    import soundfile as sf
    from PySide6.QtWidgets import QApplication, QCheckBox, QDialog, QFileDialog, QLineEdit, QMessageBox, QPushButton
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QAccessible
    from PySide6.QtTest import QTest
    from publicidad_ui import Table
    from stream_encoder import encoder_manager
    for key in ('_startup_services', '_start_configured_remote_server', '_start_remote_services', '_check_updates'):
        setattr(m.RadioAutomationMainWindow, key, lambda *_, **__: None)
    if sys.platform != 'win32':
        m.NativeBusQueue.open = classmethod(lambda cls, frames, cap: cls(native_mixer._lib, frames, cap))
    m.sd.query_devices = lambda *_, **__: []
    app = QApplication([])
    w = m.RadioAutomationMainWindow()
    e = w.audio_engine
    w.clock_timer.stop()
    w._presenter_timer.stop()
    w._tone_timer.stop()
    encoder_manager.stop_auto_connect()
    block_list = []
    lock = threading.Lock()

    class Sink:
        _op_lock = threading.RLock(); id = 'fixture'; is_connected = True; processed = True
        volume = 100; auto_connect = False; send_metadata = False
        def send_audio(self, block, *args, **kwargs):
            with lock:
                block_list.append(block[:, 0].copy())
        def disconnect(self, *args, **kwargs):
            pass

    sink = Sink()
    encoder_manager.encoders = [sink]
    encoder_manager.send_audio = lambda wet, **kw: sink.send_audio(wet)
    e.system_settings['publicidad_enabled'] = False

    def process(seconds):
        end = time.monotonic()+seconds
        while time.monotonic() < end:
            app.processEvents(); time.sleep(.005)

    def get_button(panel, name):
        return next(b for b in panel.findChildren(QPushButton) if b.accessibleName()==name)

    try:
        rate = e.master_bus.sample_rate
        paths = {}
        for filename, freq, seconds in (('a.wav',521,.38),('b.wav',787,.39),('c.wav',1087,.41),
                                        ('music.wav',229,1.),('h14m00.wav',347,1.)):
            path = root / filename
            t = np.arange(round(rate*seconds))/rate
            y = .28*np.sin(2*np.pi*freq*t)
            sf.write(path,np.column_stack((y,y)),rate)
            paths[filename] = str(path)
        folder = root / 'promos'
        folder.mkdir()
        for key in ('a.wav','b.wav'):
            shutil.copyfile(paths[key], folder / key)
        rotation = root / 'promos.rot'
        rotation.write_text('a.wav\nc.wav\n',encoding='utf8')
        if scenario == 'gestor':
            settings = m.AudioSettingsDialog(w)
            settings.tabs.setCurrentIndex(next(i for i in range(settings.tabs.count()) if settings.tabs.tabText(i)=='Locuciones'))
            settings.locuciones_tabs.setCurrentIndex(next(i for i in range(settings.locuciones_tabs.count()) if settings.locuciones_tabs.tabText(i)=='Promos'))
            panel = settings.promos_panel
            settings.resize(900,680); settings.show(); app.processEvents()
            def add(dialog):
                dialog.fields['name'].setText('Promo de ensayo')
                dialog.fields['path'].setText(paths['a.wav'])
                dialog.show(); app.processEvents()
                capture = os.environ.get('SRB_PROMOS_SCREENSHOTS')
                for suffix in ('inicio','caducidad'):
                    toggle=next(b for b in dialog.findChildren(QCheckBox) if b.accessibleName()==f'Activar fecha de {suffix}')
                    assert not toggle.isChecked()
                    assert all(not f.isEnabled() for f in dialog.findChildren(QLineEdit) if f.accessibleName().endswith(' de '+suffix))
                if capture:
                    assert dialog.grab().save(str(Path(capture)/'promo-vigencia-desactivada.png'))
                for suffix,values in (('inicio',('01','12','2026')),('caducidad',('31','12','2026'))):
                    toggle=next(b for b in dialog.findChildren(QCheckBox) if b.accessibleName()==f'Activar fecha de {suffix}')
                    toggle.setFocus(); QTest.keyClick(toggle,Qt.Key_Space)
                    assert toggle.isChecked()
                    with patch.object(QMessageBox,'warning',return_value=0) as warned:
                        dialog._validate()
                    assert warned.call_count==1 and dialog.result()!=QDialog.Accepted
                    QTest.keyClick(toggle,Qt.Key_Tab)
                    assert QApplication.focusWidget().accessibleName()==f'Día de {suffix}'
                    for piece,value in zip(('Día','Mes','Año'),values):
                        name=f'{piece} de {suffix}' if piece!='Año' else f'Año (opcional) de {suffix}'
                        field=next(f for f in dialog.findChildren(QLineEdit) if f.accessibleName()==name)
                        assert field.isEnabled() and QAccessible.queryAccessibleInterface(field).text(QAccessible.Text.Name)==name
                        field.setFocus(); QTest.keyClicks(field,value)
                if capture:
                    assert dialog.grab().save(str(Path(capture)/'promo-inicio-y-caducidad.png'))
                dialog._validate()
                return dialog.result()
            def schedule(dialog):
                for name,value in dict(name='Tanda de ensayo',hours='14,15',minutes='02',quantity='2').items():
                    dialog.fields[name].setText(value)
                dialog.fields['wait_seconds'].setValue(25)
                assert QAccessible.queryAccessibleInterface(dialog.fields['quantity']).text(QAccessible.Text.Name).startswith('Promos por tanda')
                capture = os.environ.get('SRB_PROMOS_SCREENSHOTS')
                if capture:
                    dialog.show(); app.processEvents(); dialog.grab().save(str(Path(capture)/'promos-horario-536.png'))
                dialog._validate()
                return dialog.result()
            def add_folder(dialog):
                dialog.fields['name'].setText('Carpeta de ensayo')
                selector = dialog.fields['kind']
                assert [selector.itemText(i) for i in range(selector.count())] == ['Archivo de audio','Carpeta (pistas al azar)','Archivo de rotación (.rot)']
                selector.setCurrentIndex(selector.findData('folder'))
                with patch.object(QFileDialog, 'getExistingDirectory', return_value=str(folder)) as pick:
                    get_button(dialog,'Examinar carpeta…').click()
                    pick.assert_called_once()
                capture = os.environ.get('SRB_PROMOS_SCREENSHOTS')
                if capture:
                    dialog.show(); app.processEvents(); dialog.grab().save(str(Path(capture)/'promos-fuentes-carpeta.png'))
                dialog._validate()
                return dialog.result()
            with patch.object(Table,'exec',add):
                get_button(panel,'Añadir… promos disponibles').click()
            with patch.object(Table,'exec',add_folder):
                get_button(panel,'Añadir… promos disponibles').click()
            def add_rot(dialog):
                dialog.fields['name'].setText('Rotación de ensayo')
                source = dialog.fields['kind']
                source.setCurrentIndex(source.findData('rotation'))
                with patch.object(QFileDialog, 'getOpenFileName', return_value=(str(rotation),'Rotaciones (*.rot)')) as pick:
                    get_button(dialog,'Examinar .rot…').click()
                    assert '*.rot' in pick.call_args.args[-1]
                dialog._validate()
                return dialog.result()
            with patch.object(Table,'exec',add_rot):
                get_button(panel,'Añadir… promos disponibles').click()
            with patch.object(Table,'exec',schedule):
                get_button(panel,'Añadir… horarios y cantidad por tanda').click()
            assert QAccessible.queryAccessibleInterface(panel.items).text(QAccessible.Text.Name)=='Promos disponibles'
            assert QAccessible.queryAccessibleInterface(panel.schedules).text(QAccessible.Text.Name)=='Horarios y cantidad por tanda'
            panel.enabled.setChecked(True)
            capture = os.environ.get('SRB_PROMOS_SCREENSHOTS')
            if capture:
                settings.grab().save(str(Path(capture)/'promos-gestor-536.png'))
            assert 'promos' not in e.system_settings
            with patch.object(m.ConfigManager,'save',return_value=False), patch.object(QMessageBox,'warning',return_value=0):
                settings.save_settings(e,w._get_playlist_items())
                assert 'promos' not in e.system_settings
            settings.save_settings(e,w._get_playlist_items())
            cfg = json.loads(Path(m.CONFIG_JSON_PATH).read_text(encoding='utf-8'))['system']['promos']
            assert cfg['enabled'] and len(cfg['items'])==3
            assert 'kind' not in cfg['items'][0]
            assert (cfg['items'][0]['starts'],cfg['items'][0]['expires'])==('2026-12-01','2026-12-31')
            assert all('starts' not in item and 'expires' not in item for item in cfg['items'][1:])
            assert cfg['items'][1]['kind']=='folder' and Path(cfg['items'][1]['path'])==folder
            assert cfg['items'][2]['kind']=='rotation' and Path(cfg['items'][2]['path'])==rotation
            assert [row['time'] for row in cfg['schedules']]==['14:02:00','15:02:00']
            assert [row['wait_seconds'] for row in cfg['schedules']]==[25,25]
            assert [row['quantity'] for row in cfg['schedules']]==[2,2]
            def remove_just_expiry(dialog):
                start=next(f for f in dialog.findChildren(QCheckBox) if f.accessibleName()=='Activar fecha de inicio')
                expiry=next(f for f in dialog.findChildren(QCheckBox) if f.accessibleName()=='Activar fecha de caducidad')
                assert start.isChecked() and expiry.isChecked()
                expiry.setChecked(False)
                assert all(not f.isEnabled() for f in dialog.findChildren(QLineEdit) if f.accessibleName().endswith(' de caducidad'))
                dialog._validate()
                return dialog.result()
            panel.items.setCurrentRow(0)
            with patch.object(Table,'exec',remove_just_expiry):
                get_button(panel,'Editar… promos disponibles').click()
            assert panel.draft['items'][0]['starts']=='2026-12-01' and 'expires' not in panel.draft['items'][0]
            def annual_dates(dialog):
                dialog.show();app.processEvents()
                for suffix,values in (('inicio',('24','12','')),('caducidad',('06','01',''))):
                    toggle=next(f for f in dialog.findChildren(QCheckBox) if f.accessibleName()==f'Activar fecha de {suffix}')
                    if not toggle.isChecked():
                        toggle.setFocus(Qt.TabFocusReason);QTest.keyClick(toggle,Qt.Key_Space)
                    for label,value in zip(('Día','Mes','Año (opcional)'),values):
                        field=next(f for f in dialog.findChildren(QLineEdit) if f.accessibleName()==f'{label} de {suffix}')
                        field.setFocus(Qt.TabFocusReason);field.selectAll();QTest.keyClick(field,Qt.Key_Delete)
                        QTest.keyClicks(field,value)
                        assert field.text()==value
                if capture:=os.environ.get('SRB_PROMOS_SCREENSHOTS'):
                    assert dialog.grab().save(str(Path(capture)/'promo-vigencia-anual.png'))
                dialog._validate()
                return dialog.result()
            with patch.object(Table,'exec',annual_dates):
                get_button(panel,'Editar… promos disponibles').click()
            assert panel.draft['items'][0]['starts']=='12-24' and panel.draft['items'][0]['expires']=='01-06'
            assert '24 de diciembre de cada año' in panel.items.item(0).text()
            assert '6 de enero de cada año' in panel.items.item(0).text()
            assert settings.save_settings(e,w._get_playlist_items())
            settings.close()
            reopened = m.AudioSettingsDialog(w)
            assert reopened.promos_panel.draft['items'][0]['starts']=='12-24'
            assert reopened.promos_panel.draft['items'][0]['expires']=='01-06'
            reopened.close()
            print('PASS vigencia anual de promos: años vacíos, límites independientes y reapertura',flush=True)
        else:
            annual_day=6 if scenario=='anual-vigente' else 7
            pass_due=(dt.datetime(2028,1,annual_day,14) if scenario.startswith('anual-') else dt.datetime(2026,12,14,14))
            now = [pass_due-dt.timedelta(seconds=1)]
            m.native_clock.now = lambda: now[0]
            m.native_clock.offset_us = lambda: 0
            e.system_settings['promos'] = dict(enabled=True, items=[dict(name=key,path=paths[key]) for key in ('a.wav','b.wav','c.wav')],
                schedules=[dict(name='Prueba',days=str(pass_due.weekday()+1),time='14:00:00',quantity=2,
                                immediate=scenario in ('inmediato','hora','carpeta','rotacion','anual-vigente','anual-fuera'),
                                wait_seconds=1 if scenario=='caducado' else 0)], exclusions={'hours':[14]} if scenario=='excluido' else {})
            if scenario.startswith('anual-'):
                for item in e.system_settings['promos']['items'][:2]:
                    item.update(starts='12-24',expires='01-06')
                e.system_settings['promos']['items'][2].update(starts='01-23',expires='01-29')
            if scenario == 'carpeta':
                e.system_settings['promos']['items'] = [dict(name='Carpeta de ensayo',path=str(folder),kind='folder')]
            elif scenario == 'rotacion':
                e.system_settings['promos']['items'] = [dict(name='Rotación de ensayo',path=str(rotation),kind='rotation'),
                                                         dict(name='Una promo',path=paths['b.wav'])]
            e.toks_settings['enabled']=False
            e.time_announcement_enabled = scenario == 'hora'
            e.time_announcement_format=24
            e.time_announcement_folder=str(root)
            e.manual_time_folder=''
            e.automatic_time_minutes=[0]
            e.automatic_time_exclusions=[]
            e.fade_settings['enabled']=e.time_fades['enabled']=False
            before = w._get_playlist_items()
            if scenario in ('inmediato','retardado','caducado'):
                e.player_principal.play_track(paths['music.wav'],-2,100,engine=e,send_to_broadcast=True,config=m.audio_config)
                process(.16)
            w._on_clock_tick()
            now[0] = pass_due
            w._on_clock_tick()
            if scenario=='hora':
                assert w._protected_hourly_in_progress() and len(w._pending_scheduled_events)==1
            if scenario=='retardado':
                assert len(w._pending_scheduled_events)==1 and w._pending_event_dispatch_blocker()=='esperando el fin de otra pista'
            if scenario=='caducado':
                w._pending_scheduled_events[0]['_queued_at'] -= 2
            w._on_clock_tick()  # Must not create a second batch at the same pass.
            process(2.35)
            assert w._get_playlist_items() == before and not w._pending_scheduled_events
            with lock:
                pcm = np.concatenate(block_list)
            steps = round(rate*.01)
            t = np.arange(steps)/rate
            f = (229,347,521,787,1087)
            basis = np.array([fn(2*np.pi*freq*t) for freq in f for fn in (np.sin,np.cos)]).T
            coeff = pcm[:len(pcm)//steps*steps].reshape(-1,steps) @ np.linalg.pinv(basis).T
            bands = np.linalg.norm(coeff.reshape(-1,len(f),2),axis=2)
            music, voice, a, b, c = [np.flatnonzero(bands[:,i]>.08) for i in range(len(f))]
            if scenario in ('excluido','caducado','anual-fuera'):
                assert not (len(a) or len(b) or len(c)), (a,b,c)
            else:
                assert 30<=len(a)<=42 and 30<=len(b)<=43 and not len(c), tuple(map(len,(a,b,c)))
                if max(a) >= min(b):
                    print('HANDOFF promo 1/2', handoff_fit(pcm, rate, (521,787), a, b, steps), flush=True)
                first, second, pair = (a,b,(521,787)) if a[0] < b[0] else (b,a,(787,521))
                assert verified_disjoint_handoff(pcm, rate, pair, first, second, steps)
                if scenario != 'carpeta':
                    assert a[0] < b[0]
                if scenario=='hora':
                    assert 90<=len(voice)<=108 and verified_disjoint_handoff(pcm, rate, (347,521), voice, a, steps)
                if scenario=='retardado':
                    assert len(music)>=90 and verified_disjoint_handoff(pcm, rate, (229,521), music, a, steps)
                if scenario=='inmediato':
                    print('PCMS immediate durations', int(len(music)*10), int(len(a)*10), flush=True)
                    if len(music) and max(music)>=min(a):
                        print('HANDOFF music/promo 1', handoff_fit(pcm, rate, (229,521), music, a, steps), flush=True)
                    assert 5<=len(music)<70 and verified_disjoint_handoff(pcm, rate, (229,521), music, a, steps)
            print('PCM',scenario,{freq:int(len(band)*10) for freq,band in zip(f,(music,voice,a,b,c))},flush=True)
        print('PASS Promos',scenario,flush=True)
    finally:
        encoder_manager.encoders=[]
        try:
            e.shutdown()
        finally:
            logger=logging.getLogger()
            for handler in tuple(logger.handlers):
                filename=getattr(handler,'baseFilename',None)
                if filename and Path(filename).resolve().is_relative_to(root):
                    logger.removeHandler(handler); handler.close()
