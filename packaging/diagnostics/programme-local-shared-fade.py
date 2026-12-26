"""Off-air PCM proof for a normal queued local pass and its playlist return."""
import argparse
import json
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

p=argparse.ArgumentParser()
p.add_argument('kind',choices=('planificador','informativo','enlatado'))
p.add_argument('--window',type=float,default=.15)
p.add_argument('--folder',action='store_true')
a=p.parse_args()
with tempfile.TemporaryDirectory(prefix='srb-programme-local-',ignore_cleanup_errors=True) as tmp:
    root=Path(tmp)
    os.environ.update(LOCALAPPDATA=tmp,APPDATA=tmp,SRB_MAIN_DATA_DIR=tmp)
    sys.argv[:]=[sys.argv[0],'--profile','ProgramaLocalLab']
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager,'_init_speech',lambda *_:None):
        import main_app as m
    import native_mixer
    from stream_encoder import encoder_manager
    sys.excepthook=sys.__excepthook__
    for key in ('_startup_services','_start_configured_remote_server','_start_remote_services','_check_updates'):
        setattr(m.RadioAutomationMainWindow,key,lambda *_,**__:None)
    if sys.platform!='win32':
        m.NativeBusQueue.open=classmethod(lambda cls,n,cap:cls(native_mixer._lib,n,cap))
    m.sd.query_devices=lambda *_,**__:[]
    m.accessibility.speak_player=lambda *_,**__:None
    app=QApplication([]); w=m.RadioAutomationMainWindow(); e=w.audio_engine
    for timer in ('clock_timer','_presenter_timer','_tone_timer','_ddns_timer','relay_title_timer','_update_timer','_duration_refresh_timer'):
        getattr(w,timer).stop()
    encoder_manager.stop_auto_connect()
    e.time_announcement_enabled=False; e.toks_settings['enabled']=False
    global_out=5. if a.folder else a.window
    e.fade_settings.update(enabled=True,curve='linear',overlap=global_out,out=global_out,trim_silence=False,**{'in':0.})
    e.immediate_music_handoff_seconds=.31  # must not override the tested playback
    e.time_fades['overlap']=3.
    e.system_settings['publicidad_enabled']=False
    if a.folder:
        e.folder_fades=[dict(folder=str(root),name='Ensayo',recursive=True,type='Música',enabled=True,out=a.window,**{'in':0.})]
    bus=e.master_bus; fs=bus.sample_rate
    frequency=(317.,683.,1129.)
    names=('anterior','evento','posterior')
    news=root/'informativo'; news.mkdir()
    folder=root if a.kind!='informativo' else news
    paths=[root/'anterior.wav',folder/'evento.wav',root/'posterior.wav']
    # Independent pilots plus exact-position edge markers. The voice fixture
    # is a distinguishable full-duration stand-in, with no silent tail to mask.
    rng=np.random.default_rng(94128); marker_n=round(.045*fs)
    markers=[rng.uniform(-1,1,marker_n)*.14 for _ in range(3)]
    tail_markers=[rng.uniform(-1,1,marker_n)*.14 for _ in range(2)]
    tail_offset=round(1.81*fs)
    for i,(path,freq) in enumerate(zip(paths,frequency)):
        duration=3. if i==2 else 2.2
        axis=np.arange(round(duration*fs))/fs
        y=.24*np.sin(2*np.pi*freq*axis)
        y[:marker_n]+=markers[i]
        if i<2: y[tail_offset:tail_offset+marker_n]+=tail_markers[i]
        sf.write(path,np.column_stack((y,y)),fs)
    w._playlist_replace([str(paths[0]),str(paths[2])],None,w.deck_principal_list,announce=False)
    w.list_tracks.setCurrentRow(0)
    events=[]; measured=[]; capture=[]; lock=threading.Lock()
    gates=[]
    clock_arm=bus.arm_local_ingress
    def observe_gate(old,new,offset):
        old_frames=bus.source_buffer_frames(old)
        new_frames=bus.source_buffer_frames(new)
        result=clock_arm(old,new,offset)
        gates.append((old,new,round(offset*fs),old_frames,new_frames,result))
        return result
    bus.arm_local_ingress=observe_gate
    trimmed=[]
    original_trim=m.NativeAudioQueue.trim
    def track_trim(q,limit):
        before=q.frames
        old_cursor=q.write_cursor()
        result=original_trim(q,limit)
        if before>limit:
            trimmed.append((next((key for key,entry in bus._sources.items() if entry is q),'dry/other'),
                before,q.frames,old_cursor))
        return result
    m.NativeAudioQueue.trim=track_trim
    reserve=w._hourly_pcm_release
    def seam(old, token, new, overlap, **kwargs):
        release=reserve(old,token,new,overlap,**kwargs)
        measured.append((Path(old.current_track).name,round(overlap*1000),release is not None))
        return release
    w._hourly_pcm_release=seam
    execute=w._execute_scheduled_event
    def execute_actual(ev):
        events.append((ev.get('name'),bool(ev.get('_crossfade_dispatch')),callable(ev.get('_earliest_event_pcm_at'))))
        return execute(ev)
    w._execute_scheduled_event=execute_actual
    class Sink:
        _op_lock=threading.RLock();id='fixture';volume=100;processed=True;is_connected=True
        auto_connect=False;send_metadata=False
        def send_audio(self,pcm,*_,**__):
            with lock: capture.append(np.asarray(pcm)[:,0].copy())
        def disconnect(self,*_,**__): pass
    sink=Sink(); encoder_manager.encoders=[sink];encoder_manager.send_audio=lambda wet,**kw:sink.send_audio(wet)
    event=dict(name=a.kind,action='Reproducir Archivo de Audio...',param=str(paths[1]),kind='Normal',immediate=False)
    if a.kind=='informativo':
        event.update(_informativo_due=True,_informativo_source_kind='carpeta',param=str(news))
    elif a.kind=='enlatado':
        # This test starts at the admission boundary. Folder eligibility,
        # stored schedule and calendar exclusions have their own regression.
        w._enlatado_still_eligible=lambda _ev:True
        event.update(_enlatado_show={'id':'fixture'},_enlatado_stamp=m.native_clock.now())
    try:
        w._play_deck(1)
        start=time.monotonic(); queued=False
        while time.monotonic()<start+5.15:
            if not queued and time.monotonic()>=start+.42:
                queued=True;w._queue_pending_events([event])
            app.processEvents();time.sleep(.002)
        with lock: pcm=np.concatenate(capture)
        from scipy.signal import correlate
        matched=[]
        for marker in markers:
            col=correlate(pcm,marker,mode='valid',method='fft')
            at=int(np.argmax(col))
            matched.append((at,round(float(col[at]/(marker @ marker)),4)))
        chunks=[at for at,score in matched]
        tails=[int(np.argmax(correlate(pcm,marker,mode='valid',method='fft'))) for marker in tail_markers]
        measured_media_ms=[round((tail-head)*1000/fs,2) for head,tail in zip(chunks,tails)]
        print('PROGRAMME-CLOCK',json.dumps(dict(gates=gates,tail_offsets_ms=measured_media_ms,
            target_tail_ms=round(tail_offset*1000/fs,2),head_marker_scores=matched,trimmed=trimmed,master_stats=bus._output_stats)),flush=True)
        crosses=[round(1000*(2.2-(stop-start)/fs),2) for start,stop in zip(chunks,chunks[1:])]
        print('PROGRAMME-PCM',json.dumps(dict(kind=a.kind,folder=a.folder,overlap_requests=measured,
            events=events,starts=chunks,cross_ms=crosses,native_pumped=bus._npumped_driver is not None)),flush=True)
        assert chunks[0]<chunks[1]<chunks[2], chunks
        expected=[a.window*1000, 0. if a.kind=='informativo' else a.window*1000]
        assert events==[(a.kind,True,True)],events
        assert len(measured)==2 and all(q[2] for q in measured),measured
        assert not trimmed, trimmed
        assert all(abs(value-1810.)<=1. for value in measured_media_ms), measured_media_ms
        assert all(abs(actual-target)<=2 for actual,target in zip(crosses,expected)),(crosses,expected)
    finally:
        e.shutdown();logging.shutdown()
