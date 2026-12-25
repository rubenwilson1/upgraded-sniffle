"""Real Qt settings lifecycle in a disposable profile, with active encoder audio."""
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
from unittest.mock import patch

import numpy as np
import shiboken6
import soundfile as sf
from PySide6.QtCore import QCoreApplication, QEvent, QTimer
from PySide6.QtWidgets import QApplication, QDialog

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
with tempfile.TemporaryDirectory(prefix='srb-options-lab-',ignore_cleanup_errors=True) as profile:
    os.environ.update(LOCALAPPDATA=profile,APPDATA=profile,SRB_MAIN_DATA_DIR=profile)
    sys.argv[:]=[sys.argv[0],'--profile','OpcionesLab']
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager,'_init_speech',lambda *_: None):
        import main_app as m
    import native_mixer
    from ddns_ui import DdnsPage
    from stream_encoder import encoder_manager
    sys.excepthook=sys.__excepthook__
    if sys.platform != 'win32':
        m.NativeBusQueue.open=classmethod(lambda cls,n,cap:cls(native_mixer._lib,n,cap))
    for key in ('_startup_services','_start_configured_remote_server','_start_remote_services','_check_updates'):
        setattr(m.RadioAutomationMainWindow,key,lambda *_:None)
    m.sd.query_devices=lambda *_ ,**__ :[]
    m.accessibility.speak_player=lambda *_ ,**__: None
    app=QApplication([])
    window=m.RadioAutomationMainWindow()
    e=window.audio_engine
    for name in ('clock_timer','_presenter_timer','_tone_timer','_ddns_timer','relay_title_timer','_update_timer','_duration_refresh_timer'):
        getattr(window,name).stop()
    encoder_manager.stop_auto_connect()
    fs=e.master_bus.sample_rate
    blocks=[]
    lock=threading.Lock()
    class Sink:
        id='fixture';is_connected=True;processed=True;volume=100;auto_connect=False;send_metadata=False
        _op_lock=threading.RLock()
        def send_audio(self,pcm,*_,**__):
            with lock:
                blocks.append(pcm[:,0].copy())
        def disconnect(self,*_,**__): pass
    sink=Sink();encoder_manager.encoders=[sink];encoder_manager.send_audio=lambda wet,**_:sink.send_audio(wet)
    try:
        file=Path(profile)/'musica.wav'
        tone=.25*np.sin(2*np.pi*613*np.arange(fs*15)/fs)
        sf.write(file,np.column_stack((tone,tone)),fs)
        e.fade_settings.update(enabled=False,trim_silence=True)
        w=e.player_principal
        w.play_track(str(file),-2,engine=e,config=m.audio_config,trim_silence=True)
        expiry=time.monotonic()+2
        while time.monotonic()<expiry:
            app.processEvents(); time.sleep(.01)
            with lock:
                if any(np.max(np.abs(b))>.1 for b in blocks):
                    break
        else:
            raise AssertionError('No llegó la pista al encoder aislado')
        with lock:
            blocks.clear()
        exec_dialog=QDialog.exec
        saved=[]
        original_switch=sys.getswitchinterval()
        for i in range(8):
            dialogs=[]; timer_wrappers=[]
            def perform(dialog):
                dialogs.append(dialog)
                pages=dialog.findChildren(DdnsPage)
                timer_wrappers.extend(timer for page in pages for timer in page.findChildren(QTimer))
                assert len(timer_wrappers)==1 and timer_wrappers[0].isActive()
                spin=dialog.fade_fields['silence_margin_ms']
                assert spin.minimum()==0 and spin.value()==30
                spin.setValue(0)
                QTimer.singleShot(45,dialog.reject if i<6 else dialog.accept)
                return exec_dialog(dialog)
            def save_preview(dialog,engine,**_):
                assert shiboken6.isValid(dialog) and dialog.fade_fields['silence_margin_ms'].value()==0
                saved.append(i)
                return i==7
            with patch.object(m.AudioSettingsDialog,'exec',perform), patch.object(m.AudioSettingsDialog,'save_settings',save_preview):
                window._show_settings_dialog()
            QCoreApplication.sendPostedEvents(None,QEvent.DeferredDelete)
            app.processEvents()
            assert not window.findChildren(m.AudioSettingsDialog)
            assert not shiboken6.isValid(dialogs[0]) and not shiboken6.isValid(timer_wrappers[0])
            assert sys.getswitchinterval()==original_switch
        assert saved==[6,7]
        with lock:
            # Repeated real modal construction/close delivered encoder samples.
            assert sum(map(len,blocks)) >= fs//3
            assert all(np.max(np.abs(block))>.07 for block in blocks[1:]), 'silence at captured encoder while opening options'
        print('PASS Configuración: 8 diálogos y temporizadores liberados (cancelar, guardado rechazado y aceptado); PCM continuo del encoder aislado',flush=True)
        window.show()
        e.scheduled_events = [dict(id='fixture',name='Evento de prueba',category='General',
                                  action='Reproducir Archivo de Audio...',param=str(file),
                                  schedules=[dict(days=[0],time='12:00:00')])]
        planners=[]
        for _ in range(3):
            window._toggle_scheduler(); app.processEvents()
            planners.append(window.scheduler_window)
            window._toggle_scheduler(); app.processEvents()
        assert len({id(value) for value in planners})==1
        planner=planners[0]
        initial=dict(e.scheduled_events[0])
        saves=[]
        for i in range(6):
            disposed=[]
            def drive(editor):
                disposed.append(editor)
                assert editor.windowTitle()=='Editar evento'
                QTimer.singleShot(30,editor.reject if i<5 else editor.accept)
                return exec_dialog(editor)
            with patch.object(QDialog,'exec',drive), patch.object(m.ConfigManager,'save',side_effect=lambda *_ ,**__:saves.append(i)):
                planner._add_event_dialog(0)
            QCoreApplication.sendPostedEvents(None,QEvent.DeferredDelete)
            app.processEvents()
            assert len(disposed)==1 and not shiboken6.isValid(disposed[0])
            assert not planner.findChildren(QDialog)
            assert shiboken6.isValid(planner)
            if i<5:
                assert e.scheduled_events==[initial]
        assert saves==[5] and e.scheduled_events[0]['id']=='fixture'
        print('PASS Planificador: una ventana reutilizada, editores liberados al cancelar y al guardar',flush=True)
    finally:
        encoder_manager.encoders=[];e.shutdown()
