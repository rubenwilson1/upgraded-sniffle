"""Actual scheduler and mixed audio: Monday 00, advertising, news, Monday 30."""
import datetime as dt
import json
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
from pcm_handoff_fit import verified_disjoint_handoff

with tempfile.TemporaryDirectory(prefix='srb-enlatados-pcm-',ignore_cleanup_errors=True) as tmp:
    root=Path(tmp)
    os.environ.update(LOCALAPPDATA=tmp,APPDATA=tmp,SRB_MAIN_DATA_DIR=tmp)
    sys.argv[:]=[sys.argv[0],'--profile','EnlatadosLab']
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager,'_init_speech',lambda _:None):
        import main_app as m
    import native_mixer
    from stream_encoder import encoder_manager
    sys.excepthook=sys.__excepthook__
    for key in ('_startup_services','_start_configured_remote_server','_start_remote_services','_check_updates'):
        setattr(m.RadioAutomationMainWindow,key,lambda *_:None)
    if sys.platform!='win32':
        m.NativeBusQueue.open=classmethod(lambda cls,frames,cap:cls(native_mixer._lib,frames,cap))
    m.sd.query_devices=lambda *_ ,**__:[]
    m.accessibility.speak_player=lambda *_ ,**__:None
    app=QApplication([]);w=m.RadioAutomationMainWindow();e=w.audio_engine
    for timer in ('clock_timer','_presenter_timer','_tone_timer','_ddns_timer','relay_title_timer','_update_timer','_duration_refresh_timer'):
        getattr(w,timer).stop()
    encoder_manager.stop_auto_connect()
    lock=threading.Lock(); audio=[]; marks=[]
    class Sink:
        id='fixture';is_connected=True;processed=True;volume=100;auto_connect=False;send_metadata=False
        _op_lock=threading.RLock()
        def send_audio(self,pcm,*a,**kw):
            with lock: audio.append(pcm[:,0].copy())
        def disconnect(self,*a,**kw): pass
    sink=Sink();encoder_manager.encoders=[sink];encoder_manager.send_audio=lambda wet,**kw:sink.send_audio(wet)
    fs=e.master_bus.sample_rate
    fake_now=[dt.datetime(2026,12,14,11,59,59)]
    m.native_clock.now=lambda:fake_now[0]
    try:
        show_dir=root/'episode';show_dir.mkdir()
        paths=[show_dir/'lunes 1.wav',root/'spot.wav',root/'news.wav',show_dir/'lunes 2.wav',show_dir/'jueves 1.wav']
        freqs=(300,600,900,1500,2200)
        lengths=(.51,.44,.56,.52,.48)
        for path,f,duration in zip(paths,freqs,lengths):
            wave=.25*np.sin(2*np.pi*f*np.arange(round(fs*duration))/fs)
            sf.write(path,np.column_stack((wave,wave)),fs)
        e.fade_settings['enabled']=False;e.time_fades['enabled']=False;e.time_announcement_enabled=False;e.toks_settings['enabled']=False
        w.list_tracks.clear()
        e.scheduled_events=[]
        e.informativo_events=[dict(name='Informativo', action='Reproducir Archivo de Audio...',kind='Normal',param=str(paths[2]),
                immediate=False,schedules=[dict(days=[0],time='12:30:00')])]
        e.system_settings['enlatados']=dict(programmes=[dict(name='H Show',id='hshow',source='folder',folder=str(show_dir),
            folder_mode='ordered',folder_order=[p.name for p in (paths[0],paths[3],paths[4])],immediate=False,wait_minutes=3,
            schedule_groups=[dict(weekdays=[1,4],hours='12',minutes='00,30',seconds='00')])],exclusions={})
        cfg={'spots':[dict(path=str(paths[1]),kind='file',scheduled_slots=dict(days=[0],hours=[12],minutes=[15]))],
             'times':[dict(name='Publicidad entre bloques',days='1',time='12:15:00')],'block':{'actions':[]}}
        data=Path(m.DATA_DIR);data.mkdir(parents=True,exist_ok=True)
        (data/'publicidad-borrador.json').write_text(json.dumps(cfg),encoding='utf-8')
        def pump(seconds,clock=False):
            end=time.monotonic()+seconds; next_clock=0
            while time.monotonic()<end:
                app.processEvents()
                if clock and time.monotonic()>=next_clock:
                    w._on_clock_tick(); next_clock=time.monotonic()+.1
                time.sleep(.005)
        pump(1.5)
        with lock:
            assert sum(map(len,audio))>=fs//2
            audio.clear()
        w._on_clock_tick()
        for minute in (0,15,30):
            fake_now[0]=dt.datetime(2026,12,14,12,minute)
            with lock:
                marks.append(sum(len(x) for x in audio))
            pump(1.7,clock=True)
        with lock:
            pcm=np.concatenate(audio)
        width=round(fs*.01); axis=np.arange(width)/fs
        basis=np.array([fn(2*np.pi*f*axis) for f in freqs for fn in (np.sin,np.cos)]).T
        fit=pcm[:len(pcm)//width*width].reshape(-1,width)@np.linalg.pinv(basis).T
        bands=np.linalg.norm(fit.reshape(-1,len(freqs),2),axis=2)
        bands_by_tone=[np.flatnonzero(bands[:,i]>.07) for i in range(len(freqs))]
        assert not len(bands_by_tone[-1]), 'un archivo distinto salió sin su propio pase'
        for i,(tone,length) in enumerate(zip(bands_by_tone[:4],lengths)):
            assert (length-.06)*100<=len(tone)<=(length+.04)*100,(i,len(tone))
        bounds=[(int(x[0]*width),int(x[-1]*width)) for x in bands_by_tone[:4]]
        # Verify the schedule boundary at real sample indices. A 10 ms fit
        # window can begin before the marker while containing audio only after
        # it, because the sink stores blocks whose size is not a multiple of
        # the fit window. Check the raw samples on the pre-boundary side too.
        for mark in marks[1:]:
            assert np.max(np.abs(pcm[mark-width:mark])) < .01,(marks,bounds,mark)
        for idx in range(3):
            end = marks[idx+1] if idx+1 < len(marks) else len(pcm)
            start = marks[idx]
            length = end-start
            phase = pcm[start:start+length//width*width].reshape(-1,width)@np.linalg.pinv(basis).T
            audible = np.linalg.norm(phase.reshape(-1,len(freqs),2),axis=2) > .07
            expected = [idx] if idx < 2 else [2,3]
            for tone in range(len(freqs)):
                count = np.count_nonzero(audible[:,tone])
                if tone in expected:
                    assert (lengths[tone]-.06)*100 <= count <= (lengths[tone]+.04)*100,(idx,tone,count,marks,bounds)
                else:
                    assert count==0,(idx,tone,count,marks,bounds)
        assert verified_disjoint_handoff(pcm,fs,freqs[2:4],bands_by_tone[2],bands_by_tone[3],width),bounds
        assert not w.list_tracks.count() and not e.scheduled_events
        print('PASS PCM enlatados: lunes 1, publicidad, informativo, lunes 2; nunca jueves 1:',bounds,flush=True)
    finally:
        encoder_manager.encoders=[];encoder_manager.stop_auto_connect();e.shutdown()
