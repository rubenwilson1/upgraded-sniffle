"""Actual Planner editor and simulated mix, with an isolated profile and audio only."""
from pathlib import Path
import datetime as dt
import json
import os
import sys
import tempfile
import threading
import time
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtGui import QAccessible
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (QApplication,QCheckBox,QComboBox,QDialog,QDialogButtonBox,
                               QFileDialog,QLineEdit,QMessageBox,QPushButton)
import numpy as np
import soundfile as sf

label='Insertar pista aleatoria'
with tempfile.TemporaryDirectory(prefix='srb-planificador-aleatoria-',ignore_cleanup_errors=True) as tmp:
    root=Path(tmp)
    os.environ.update(LOCALAPPDATA=tmp,APPDATA=tmp,SRB_MAIN_DATA_DIR=tmp)
    sys.argv[:]=[sys.argv[0],'--profile','AleatoriaLab']
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager,'_init_speech',lambda _:None):
        import main_app as m
    import native_mixer
    import stream_encoder
    sys.excepthook=sys.__excepthook__
    app=QApplication([])
    for name in ('_startup_services','_start_configured_remote_server','_start_remote_services','_check_updates'):
        setattr(m.RadioAutomationMainWindow,name,lambda *_:None)
    if sys.platform!='win32':
        m.NativeBusQueue.open=classmethod(lambda cls,frames,cap:cls(native_mixer._lib,frames,cap))
    m.sd.query_devices=lambda *_,**__:[]
    speech=[]
    m.accessibility.speak_player=lambda text,**__:speech.append(text)
    w=m.RadioAutomationMainWindow(); e=w.audio_engine
    for timer in ('clock_timer','_presenter_timer','_tone_timer','_ddns_timer','relay_title_timer','_update_timer','_duration_refresh_timer'):
        getattr(w,timer).stop()
    stream_encoder.encoder_manager.stop_auto_connect()
    folder=root/'Pistas de muestra.m3u'; folder.mkdir(); sub=folder/'Dentro'; sub.mkdir(); empty=root/'Sin audio';empty.mkdir()
    fs=e.master_bus.sample_rate
    def tone(path, freq, duration=.54):
        x=.25*np.sin(2*np.pi*freq*np.arange(round(fs*duration))/fs)
        sf.write(path,np.column_stack((x,x)),fs)
    tone(folder/'primera.wav',897); tone(sub/'segunda.wav',1473); music=root/'lista.wav';tone(music,311,5.)
    monday=dt.datetime(2026,12,14,12)
    stamp=[monday-dt.timedelta(seconds=1)]
    m.native_clock.now=lambda:stamp[0]
    e.fade_settings.update(enabled=False,trim_silence=False)
    e.time_announcement_enabled=False;e.toks_settings['enabled']=False
    e.system_settings['publicidad_enabled']=False
    e.informativo_events=[]
    e.scheduled_events=[]
    record=[]
    lock=threading.Lock()
    class Sink:
        id='fixture'; is_connected=True; processed=True; volume=100; auto_connect=False; send_metadata=False
        _op_lock=threading.RLock()
        def send_audio(self,pcm,*a,**kw):
            with lock: record.append(pcm[:,0].copy())
        def disconnect(self,*a,**kw): pass
    sink=Sink()
    stream_encoder.encoder_manager.encoders=[sink]
    stream_encoder.encoder_manager.send_audio=lambda wet,**kw:sink.send_audio(wet)
    def pump(seconds):
        target=time.monotonic()+seconds
        while time.monotonic()<target:
            app.processEvents();time.sleep(.005)
    def button(node, caption):
        return next(item for item in node.findChildren(QPushButton) if item.text()==caption)
    def accept(dialog):
        box=dialog.findChild(QDialogButtonBox,options=Qt.FindDirectChildrenOnly)
        box.button(box.StandardButton.Ok).click()
    def drive(dialog):
        dialog.show();app.processEvents()
        title=dialog.windowTitle()
        if title in ('Nuevo Evento Programado','Editar evento'):
            if title.startswith('Nuevo'):
                field=dialog.findChild(QLineEdit,options=Qt.FindDirectChildrenOnly)
                field.setText('Bloque de prueba aleatorio')
                next(c for c in dialog.findChildren(QComboBox) if c.accessibleName()=='Categoría del evento').setCurrentText('General')
            button(dialog,'Configuración del evento...').click()
            accept(dialog)
        elif title=='Configuración del evento':
            button(dialog,'Acción del evento...').click()
            if not e.scheduled_events:
                hours=next(b for b in dialog.findChildren(QPushButton) if b.text().startswith('Gestionar horarios...'))
                hours.click()
            button(dialog,'Aceptar configuración').click()
        elif title=='Acción del evento':
            action=next(item for item in dialog.findChildren(QComboBox) if item.accessibleName()=='Acción del evento')
            assert QAccessible.queryAccessibleInterface(action).role()==QAccessible.Role.ComboBox
            assert action.findText(label)>=0
            direction=Qt.Key_Down
            if not e.scheduled_events:
                while action.currentText()!=label:
                    previous=action.currentIndex();QTest.keyClick(action,direction)
                    assert action.currentIndex()!=previous
            else:
                assert action.currentText()==label
            path=next(field for field in dialog.findChildren(QLineEdit) if field.accessibleName()=='Carpeta musical')
            if not e.scheduled_events:
                with patch.object(QFileDialog,'getExistingDirectory',return_value=str(folder)) as select:
                    candidates=[b for b in dialog.findChildren(QPushButton) if b.text()=='Examinar...']
                    found=next(b for b in candidates if b.isVisible() and b.isEnabled())
                    found.click();select.assert_called_once()
            assert path.text()==str(folder)
            if (screenshot:=os.environ.get('SRB_RANDOM_TEST_SCREENSHOT')):
                action.setFocus(); app.processEvents(); assert dialog.grab().save(screenshot)
            dialog.accept()
        elif title=='Gestionar horarios del evento':
            button(dialog,'Añadir horario').click()
            accept(dialog)
        elif title=='Añadir horario':
            for name,value in (('Hora,','12'),('Minutos,','00'),('Segundos,','00')):
                next(f for f in dialog.findChildren(QLineEdit) if f.accessibleName().startswith(name)).setText(value)
            next(b for b in dialog.findChildren(QCheckBox) if b.text()=='Lunes').setChecked(True)
            accept(dialog)
        else:
            raise AssertionError(title)
        return dialog.result()
    try:
        settings=m.RadioScheduler(e,w)
        with patch.object(QDialog,'exec',drive),patch.object(QMessageBox,'warning',side_effect=lambda *a:(_ for _ in ()).throw(AssertionError(a[1:]))):
            settings._add_event_dialog()
            assert len(e.scheduled_events)==1,e.scheduled_events
            settings._add_event_dialog(0)
        event=e.scheduled_events[0]
        saved=json.loads(Path(m.CONFIG_JSON_PATH).read_text(encoding='utf8'))['scheduler']['events'][0]
        assert (saved['action'],saved['param'],saved['schedules'][0]['time'])==(label,str(folder),'12:00:00'),saved
        assert event['action']==label
        w.list_tracks.add_track_path(str(music))
        count=w.list_tracks.count()
        prior=[w.list_tracks.get_item_path(w.list_tracks.item(i)) for i in range(count)]
        picks=[]
        original_deck_play=m.AudioPlayerDeck.play_track
        def take(deck,path,*args,**kwargs):
            if Path(path) in (folder/'primera.wav',sub/'segunda.wav'):
                picks.append(Path(path).name)
            return original_deck_play(deck,path,*args,**kwargs)
        with patch.object(m.AudioPlayerDeck,'play_track',take):
            pump(.8)
            with lock: record.clear()
            w._on_clock_tick();stamp[0]=monday;w._on_clock_tick();pump(.9)
            assert len(picks)==1,picks
            assert w._planner_m3u_owner is None and w._event_m3u_principal_source is None
            e.scheduled_events[0]=dict(event,immediate=True,schedules=[dict(time='12:01:00',days=[0])])
            stamp[0]=monday+dt.timedelta(minutes=1);w._on_clock_tick();pump(.9)
            assert sorted(picks)==['primera.wav','segunda.wav'],picks
            deck=e.player_principal
            assert deck.is_playing, 'Principal no retomó la programación'
            e.stop_principal(); pump(.1)
            deck.play_track(str(music),-2,100,engine=e,send_to_broadcast=True,config=m.audio_config)
            pump(.25);active=deck._play_token
            w._execute_immediate_event(dict(event,param=str(empty),immediate=True))
            pump(.2)
            assert deck.is_playing and deck._play_token==active and len(picks)==2
        assert [w.list_tracks.get_item_path(w.list_tracks.item(i)) for i in range(w.list_tracks.count())]==prior
        with lock: pcm=np.concatenate(record)
        length=round(.01*fs);t=np.arange(length)/fs
        funcs=np.array([f(2*np.pi*hz*t) for hz in (897,1473) for f in (np.sin,np.cos)]).T
        fit=pcm[:len(pcm)//length*length].reshape(-1,length)@np.linalg.pinv(funcs).T
        counts=np.count_nonzero(np.linalg.norm(fit.reshape(-1,2,2),axis=2)>.075,axis=0)
        assert all(48<=n<=57 for n in counts),(picks,counts)
        # Superpuesto: reuse the selected file, not a second draw. One file in
        # this folder lets us check the actual deck path without changing the bag.
        overlay=root/'Superpuesta';overlay.mkdir();tone(overlay/'capa.wav',1740)
        w._execute_immediate_event(dict(event,param=str(overlay),immediate=True,kind='Superpuesto'))
        pump(.15)
        assert len(w._overlay_decks)==1 and w._overlay_decks[0].is_playing
        assert deck.is_playing and deck._play_token==active
        pump(.7)
        assert not any(layer.is_playing for layer in w._overlay_decks)
        print('PASS pista aleatoria: acción accesible, carpeta guardada y reabierta, una pista por pase, subcarpeta, no toca la lista ni corta por carpeta vacía, superposición sin detener Principal',picks,counts,flush=True)
    finally:
        stream_encoder.encoder_manager.encoders=[]
        e.shutdown()
