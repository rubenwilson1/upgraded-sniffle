"""Disposable folder-source cue proof, no live devices or endpoints."""
import datetime as dt
import logging
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
from unittest.mock import patch

import numpy as np
import soundfile as sf
from PySide6.QtWidgets import QApplication

case = sys.argv[1]
assert case in ('carpeta', 'renovado', 'caducado')
with tempfile.TemporaryDirectory(prefix='srb-folder-news-', ignore_cleanup_errors=True) as temp:
    root = Path(temp)
    os.environ.update(LOCALAPPDATA=temp, APPDATA=temp, SRB_MAIN_DATA_DIR=temp)
    sys.argv[:] = [sys.argv[0], '--profile', 'FolderNewsProof']
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager, '_init_speech', lambda *_: None):
        import main_app as m
    from informativo_ui import BulletinDialog, FOLDER
    from stream_encoder import encoder_manager
    if sys.platform != 'win32':
        from native_mixer import _lib
        m.NativeBusQueue.open=classmethod(lambda cls, frames, count: cls(_lib,frames,count))
    sys.excepthook = sys.__excepthook__
    m.accessibility.speak_player = lambda *_, **__: None
    for method in ('_startup_services', '_start_configured_remote_server', '_start_remote_services', '_check_updates'):
        setattr(m.RadioAutomationMainWindow,method,lambda *_,**__:None)
    app = QApplication([])
    win = m.RadioAutomationMainWindow()
    engine = win.audio_engine
    for timer in ('clock_timer','_presenter_timer','_tone_timer'):
        getattr(win,timer).stop()
    encoder_manager.stop_auto_connect()
    captures=[]; lock=threading.Lock()
    class Sink:
        id='folder-proof'; _op_lock=threading.RLock(); is_connected=True; processed=True
        volume=100; auto_connect=False; send_metadata=False
        def send_audio(self, block, *_,**__):
            with lock: captures.append(block[:,0].copy())
        def disconnect(self,*_,**__): pass
    sink=Sink(); encoder_manager.encoders=[sink]; encoder_manager.send_audio=lambda pcm,**_:sink.send_audio(pcm)
    fs=engine.master_bus.sample_rate
    folder=root/'boletin'; folder.mkdir()
    primary=folder/'informativo.wav'; alternative=folder/'otra.wav'; renew=root/'renovado.wav'; voice_file=root/'h01m00.wav'
    def tone(path, hz, seconds):
        t=np.arange(round(fs*seconds))/fs
        a=.30*np.sin(2*np.pi*hz*t)
        sf.write(path,np.column_stack((a,a)),fs)
    tone(voice_file,317,6.)
    tone(primary,1031,7.)
    if case=='carpeta': tone(alternative,1217,7.)
    if case=='renovado': tone(renew,1451,7.)
    engine.time_announcement_enabled=True
    engine.automatic_time_minutes=[0]
    engine.automatic_time_exclusions=[]
    engine.informativo_exclusions={}
    engine.time_announcement_format=12
    engine.time_announcement_folder=temp
    engine.toks_settings['enabled']=False
    engine.system_settings['publicidad_enabled']=False
    engine.fade_settings.update(enabled=False,trim_silence=False)
    engine.time_fades.update(enabled=True,**{'in':0.,'out':0.,'overlap':3.})
    slot={'time':'13:00:00','days':[0]}
    dlg=BulletinDialog(win,dict(name='Informativo aislado',action='Reproducir Archivo de Audio...',param=str(primary),
        schedules=[slot],kind='Normal',immediate=False,wait_seconds=1 if case=='caducado' else 0))
    dlg.kind.setCurrentIndex(dlg.kind.findData(FOLDER)); dlg.source.setText(str(folder)); dlg._accept_bulletin()
    assert dlg.result_event['_informativo_source_kind']==FOLDER
    engine.informativo_events=[dlg.result_event]
    engine.scheduled_events=[dict(name='Retransmision de control',action='Iniciar retransmisión',param='http://127.0.0.1:1/never-connect',
                                  schedules=[slot],kind='Normal',immediate=False)]
    orders=[]; draws=[]; gated=[]
    original_resolve=m.pick_random_audio_from_folder
    def choose(source):
        picked=original_resolve(source)
        if source==str(folder): draws.append(picked)
        return picked
    m.pick_random_audio_from_folder=choose
    execute=win._execute_event_action
    def observe(event):
        if event.get('_informativo_due'):
            orders.append('boletín')
            gated.append(callable(event.get('_earliest_event_pcm_at')))
        if event.get('action')=='Iniciar retransmisión':
            orders.append('retransmisión')
            return  # observe dispatch only, never make a network connection
        return execute(event)
    win._execute_event_action=observe
    origin=time.monotonic(); stamp=dt.datetime(2026,12,21,12,59,58)
    m.native_clock.now=lambda:stamp+dt.timedelta(seconds=time.monotonic()-origin)
    m.native_clock.offset_us=lambda:0
    updated=False
    try:
        while time.monotonic()-origin<9.7:
            if case=='renovado' and not updated and time.monotonic()-origin>=3.0:
                os.replace(renew,primary); updated=True
            win._on_clock_tick(); app.processEvents(); time.sleep(.012)
        with lock: pcm=np.concatenate(captures)
        n=round(fs*.01); t=np.arange(n)/fs
        bands=(317,1031,1217,1451)
        basis=np.array([fn(2*np.pi*f*t) for f in bands for fn in (np.sin,np.cos)]).T
        blocks=pcm[:len(pcm)//n*n].reshape(-1,n)
        strength=np.linalg.norm((blocks@np.linalg.pinv(basis).T).reshape(-1,len(bands),2),axis=2)
        edges=[np.flatnonzero(b>.085) for b in strength.T]
        voice, old, other, new=edges
        assert len(voice)>=590,(case,len(voice),orders,draws)
        if case=='caducado':
            assert orders==['retransmisión'] and not draws and not gated and not any(map(len,(old,other,new)))
            print('FOLDER-LEAD-EXPIRED no draw, no bulletin PCM; relay follows hourly voice',flush=True)
        else:
            assert orders==['boletín'] and gated==[True] and len(draws)==1 and any(row['name']=='Retransmision de control' for row in win._pending_scheduled_events),(orders,gated,draws)
            if case=='renovado':
                assert updated and draws==[str(primary)] and not len(old) and not len(other) and len(new)>=300
                news=new
            else:
                assert not len(new) and bool(len(old)) != bool(len(other))
                news=old if len(old) else other
                assert draws==[str(primary if len(old) else alternative)]
            overlap=(int(voice[-1])+1-int(news[0]))*10
            assert 2930<=overlap<=3070,(case,overlap,orders,draws)
            print('FOLDER-LEAD-PASS',case,overlap,'ms, one selected file, relay held, only current audio',flush=True)
    finally:
        encoder_manager.encoders=[]
        engine.shutdown(); logging.shutdown()
