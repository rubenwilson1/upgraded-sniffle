"""Isolated Alt+P Qt keyboard fixture, no production settings or outputs."""
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch
import time
import math
import wave
from array import array
from PySide6.QtCore import QTimer,Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication,QComboBox,QDialogButtonBox,QInputDialog,QLineEdit

with tempfile.TemporaryDirectory(prefix='srb-enlatado-alt-p-',ignore_cleanup_errors=True) as tmp:
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
    os.environ.update(LOCALAPPDATA=tmp,APPDATA=tmp,SRB_MAIN_DATA_DIR=tmp)
    sys.argv[:]=[sys.argv[0],'--profile','AltPLab']
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager,'_init_speech',lambda *_:None):
        import main_app as m
    from stream_encoder import encoder_manager
    sys.excepthook=sys.__excepthook__
    for key in ('_startup_services','_start_configured_remote_server','_start_remote_services','_check_updates'):
        setattr(m.RadioAutomationMainWindow,key,lambda *_:None)
    m.sd.query_devices=lambda *a,**k:[]
    announcements=[]
    m.accessibility.speak_player=lambda text,**k:announcements.append(text)
    app=QApplication([]); w=m.RadioAutomationMainWindow(); e=w.audio_engine
    for key in ('clock_timer','_presenter_timer','_tone_timer'):
        getattr(w,key).stop()
    encoder_manager.stop_auto_connect();encoder_manager.encoders=[]
    from collections import deque
    sent=[]
    real_dispatch=w._execute_immediate_event
    w._execute_immediate_event=sent.append
    root=Path(tmp)
    path=root/'episode.wav'
    signal=array('h',(int(6000*math.sin(2*math.pi*431*n/44100)) for n in range(44100)))
    with wave.open(str(path),'wb') as output:
        output.setparams((1,2,44100,0,'NONE','not compressed'))
        output.writeframes(signal.tobytes())
    rows=[dict(id='one',name='Primero',source='files',files=[str(path)]),
          dict(id='two',name='Segundo',source='files',files=[str(path)])]
    e.system_settings['enlatados']=dict(programmes=rows,exclusions={})
    def programme(show,delay):
        return dict(name=show['name'],action='Reproducir Archivo de Audio...',param=str(path),kind='Normal',
                    wait_minutes=5,_queued_at=time.monotonic()-delay,_queued_wall=time.time()-delay,
                    _enlatado_show=show,_enlatado_stamp=m.native_clock.now())
    oldest,newer=programme(rows[0],2),programme(rows[1],1)
    unrelated=dict(name='Informativo',action='Reproducir Archivo de Audio...',param=str(path),kind='Normal',
                   wait_minutes=5,_informativo_due=True,_queued_at=time.monotonic()-3,_queued_wall=time.time()-3)
    w._pending_scheduled_events=deque([unrelated,newer])
    w._dtmf_events=deque([oldest])
    def shortcut(target):
        QTest.keyClick(target,Qt.Key_P,Qt.AltModifier)
        app.processEvents()
    def assert_no_dialog():
        assert app.activeModalWidget() is None
    try:
        w.show();w.activateWindow();w.deck_principal_list.setFocus();QTest.qWait(30)
        assert w.isActiveWindow()
        shortcut(w.deck_principal_list);assert_no_dialog()
        assert len(sent)==1 and sent[0]['name']=='Primero' and sent[0]['_manual_dispatch'],sent
        assert list(w._pending_scheduled_events)==[unrelated,newer] and not w._dtmf_events
        assert 'Lanzando programa enlatado: Primero' in announcements
        other=QLineEdit();other.show();other.activateWindow();other.setFocus();QTest.qWait(40)
        assert other.isActiveWindow() and not w.isActiveWindow()
        shortcut(other);assert len(sent)==1
        other.close();w.activateWindow();w.deck_principal_list.setFocus();QTest.qWait(20)
        w._pending_scheduled_events=deque([unrelated]);shortcut(w.deck_principal_list);assert_no_dialog()
        assert announcements[-1]=='No hay programas enlatados en cola' and list(w._pending_scheduled_events)==[unrelated]
        w._pending_scheduled_events=deque([newer]);w._execute_immediate_event=real_dispatch
        capture=[]
        class Sink:
            from threading import RLock
            _op_lock=RLock()
            id='enlatado-fixture';is_connected=True;processed=True;volume=100;auto_connect=False;send_metadata=False
            def send_audio(self,pcm,*args,**kwargs):capture.append(float(abs(pcm).max()))
            def disconnect(self,*args,**kwargs):pass
        sink=Sink();encoder_manager.encoders=[sink]
        encoder_manager.send_audio=lambda pcm,*a,**k:sink.send_audio(pcm)
        shortcut(w.deck_principal_list);assert_no_dialog()
        end=time.monotonic()+2.5
        while time.monotonic()<end and not any(value>.05 for value in capture):
            app.processEvents();time.sleep(.005)
        assert any(value>.05 for value in capture),capture
        assert 'Lanzando programa enlatado: Segundo' in announcements,announcements
        assert w._enlatados_next_consumed()=={}
        print('ALT-P-PASS sin selector; solo cola y ventana principal',flush=True)
        print('ALT-P-PCM',round(max(capture),4),flush=True)
    finally:
        encoder_manager.encoders=[]
        e.shutdown()
