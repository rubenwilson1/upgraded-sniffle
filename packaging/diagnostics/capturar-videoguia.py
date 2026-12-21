"""Capture a disposable demonstration profile, not a studio desktop."""
import json, math, os, sys, tempfile, time, wave
from array import array
from pathlib import Path
from unittest.mock import patch
from PySide6.QtCore import Qt,QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication,QCheckBox,QComboBox,QDialogButtonBox,QFileDialog,QLineEdit,QPushButton

repo=Path(__file__).resolve().parents[2];sys.path.insert(0,str(repo))
out=Path(sys.argv[1]).resolve();out.mkdir(parents=True,exist_ok=True)
with tempfile.TemporaryDirectory(prefix='RadioDemostracion-',ignore_cleanup_errors=True) as tmp:
    root=Path(tmp);os.environ.update(LOCALAPPDATA=tmp,APPDATA=tmp,SRB_MAIN_DATA_DIR=tmp)
    os.chdir(root)
    os.environ['QT_AUTO_SCREEN_SCALE_FACTOR']='0'
    sys.argv[:]=[sys.argv[0],'--profile','Radio de prueba']
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager,'_init_speech',lambda *_:None):
        import main_app as m
    sys.excepthook=sys.__excepthook__
    from stream_encoder import encoder_manager,Encoder,EncoderEditDialog
    from native_audio.test_encoder_stream import FakeServer
    for method in ('_startup_services','_start_configured_remote_server','_start_remote_services','_check_updates'):
        setattr(m.RadioAutomationMainWindow,method,lambda *_:None)
    m.accessibility.speak_player=lambda *a,**k:None
    app=QApplication([]);w=m.RadioAutomationMainWindow();e=w.audio_engine
    for key in ('clock_timer','_presenter_timer','_tone_timer'):getattr(w,key).stop()
    encoder_manager.stop_auto_connect();encoder_manager.encoders=[]
    shots=[];errors=[];server=None
    def settle(wait=75):
        until=time.monotonic()+wait/1000
        while time.monotonic()<until:
            app.processEvents();time.sleep(.004)
    def snap(widget,name):
        print(name,flush=True)
        settle();image=widget.grab()
        assert image.width()>=240 and image.height()>=115 and image.save(str(out/(name+'.png'))),name
        shots.append({'name':name,'width':image.width(),'height':image.height(),'title':widget.windowTitle()})
    def click(widget,label):
        button=next(b for b in widget.findChildren(QPushButton) if b.isVisible() and b.text().replace('&','').startswith(label))
        QTest.mouseClick(button,Qt.LeftButton)
    def tab(widget,label):
        widget.setCurrentIndex(next(i for i in range(widget.count()) if widget.tabText(i).replace('&','')==label));settle()
        return widget.currentWidget()
    def ok(widget):
        boxes=widget.findChildren(QDialogButtonBox,options=Qt.FindDirectChildrenOnly)
        button=next(b for box in boxes if (b:=box.button(QDialogButtonBox.Ok)) is not None and b.isVisible())
        QTest.mouseClick(button,Qt.LeftButton)
    def in_modal(callback):
        def actual():
            try:
                dlg=app.activeModalWidget();assert dlg is not None
                callback(dlg)
            except BaseException as err:
                errors.append(repr(err))
                if app.activeModalWidget():app.activeModalWidget().reject()
        QTimer.singleShot(50,actual)
    music=Path('Musica');music.mkdir();files=[music/(name+'.wav') for name in ('Pista de prueba A','Pista de prueba B')]
    for path,freq in zip(files,(220,330)):
        fs=44100
        data=array('h',(round(2500*math.sin(2*math.pi*freq*n/fs)+800*math.sin(3*math.pi*freq*n/fs)) for n in range(fs*20)))
        with wave.open(str(path),'wb') as f:
            f.setparams((1,2,fs,0,'NONE','not compressed'));f.writeframes(data.tobytes())
    try:
        w.resize(1220,780);w.show();w.activateWindow();settle(170);snap(w,'02-01-principal-vacio')
        def profile(d):
            snap(d,'02-02-gestionar-perfiles');d.reject()
        in_modal(profile);w._manage_profiles();assert not errors,errors
        d=m.AudioSettingsDialog(w);d.resize(1000,720);d.show();settle()
        audio=tab(d.tabs,'Audio');tab(audio,'Salidas');snap(d,'02-03-salidas-audio');d.reject()
        w.activateWindow();w.deck_principal_list.setFocus();settle()
        with patch.object(QFileDialog,'getOpenFileNames',return_value=([str(p) for p in files],'')):
            w._menu_add_files()
        assert w.list_tracks.count()==2
        snap(w,'03-01-pistas-en-principal')
        with patch.object(QFileDialog,'getExistingDirectory',return_value=str(music)):
            w._menu_add_random_folder()
        assert w.list_tracks.count()==3
        snap(w,'03-02-carpeta-aleatoria')
        w.list_tracks.setCurrentRow(0);w._play_deck(1);settle(270);assert e.player_principal.is_playing
        snap(w,'03-03-pista-sonando');e.stop_principal()
        w._toggle_scheduler();planner=w.scheduler_window;planner.resize(970,620);settle();snap(planner,'04-01-planificador')
        def new_event(dialog):
            dialog.findChild(QLineEdit).setText('Identificación de prueba');snap(dialog,'04-02-nuevo-evento')
            category=next(field for field in dialog.findChildren(QComboBox) if field.accessibleName()=='Categoría del evento');category.setCurrentText('General')
            def settings(child):
                snap(child,'04-03-configuracion-evento')
                def action(action_dialog):
                    field=next(f for f in action_dialog.findChildren(QLineEdit) if f.isVisible())
                    field.setText(str(files[0]));snap(action_dialog,'04-04-accion-archivo');click(action_dialog,'Aceptar')
                in_modal(action);click(child,'Acción del evento')
                def times(schedule):
                    def hour(digits):
                        for label,value in (('Hora,','14'),('Minutos,','00'),('Segundos,','00')):
                            field=next(f for f in digits.findChildren(QLineEdit) if f.accessibleName().startswith(label));field.setText(value)
                        next(c for c in digits.findChildren(QCheckBox) if c.text()=='Lunes').setChecked(True)
                        snap(digits,'04-05-hora-y-dias');ok(digits)
                    in_modal(hour);click(schedule,'Añadir horario');snap(schedule,'04-06-horario-en-lista');ok(schedule)
                in_modal(times);click(child,'Gestionar horarios');click(child,'Aceptar configuración')
            in_modal(settings);click(dialog,'Configuración del evento');settle();ok(dialog)
        in_modal(new_event);planner._add_event_dialog();assert not errors,errors
        assert any(q.get('name')=='Identificación de prueba' for q in e.scheduled_events)
        snap(planner,'04-07-evento-programado');planner.hide()
        server=FakeServer(password='radio-ejemplo')
        enc=Encoder(name='Radio de prueba',server_type='Icecast Externo',host='127.0.0.1',port=server.port,
                    mount='/prueba',user='source',password='radio-ejemplo',codec='MP3',bitrate=128,send_metadata=False)
        form=EncoderEditDialog(enc,w);form.show();snap(form,'05-01-codificador-datos');form.reject()
        encoder_manager.encoders=[enc]
        d=m.AudioSettingsDialog(w);d.resize(1000,700);d.show();red=tab(d.tabs,'Red');tab(red,'Encoders')
        snap(d,'05-02-lista-codificadores')
        w.list_tracks.setCurrentRow(0);w._play_deck(1);settle(270)
        d.list_encoders.setCurrentRow(0);d.list_encoders.setFocus();QTest.keyClick(d.list_encoders,Qt.Key_Space)
        end=time.monotonic()+5
        while time.monotonic()<end and not enc.is_connected:settle(65)
        assert enc.is_connected,(enc.last_error,d.list_encoders.item(0).checkState())
        settle(980);assert d.list_encoders.item(0).checkState()==Qt.Checked
        stream_deadline=time.monotonic()+4
        while len(server.stream)<1500 and time.monotonic()<stream_deadline:settle(90)
        assert len(server.stream)>=1500,(len(server.stream),server.error)
        (out/'emision-de-prueba.mp3').write_bytes(bytes(server.stream))
        snap(d,'06-01-codificador-en-linea');d.reject();snap(w,'06-02-reproduccion')
        (out/'capturas.json').write_text(json.dumps(dict(version='1.70.597-dev',platform=sys.platform,shots=shots),ensure_ascii=False,indent=2),encoding='utf8')
    finally:
        for enc in encoder_manager.encoders:
            if enc.is_connected:enc.disconnect()
        encoder_manager.encoders=[];e.shutdown()
        if server is not None:server.stop()
