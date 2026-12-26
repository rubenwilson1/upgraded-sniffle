"""Off-air PCM proof for a normal queued local pass and its playlist return."""
import argparse
import datetime as dt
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
p.add_argument('kind',choices=('publicidad',))
p.add_argument('--observe',action='store_true')
p.add_argument('--immediate',action='store_true')
p.add_argument('--fixed-close',action='store_true')
p.add_argument('--return-to-playlist',action='store_true')
p.add_argument('--window',type=float,default=.15)
p.add_argument('--folder',action='store_true')
a=p.parse_args()
with tempfile.TemporaryDirectory(prefix='srb-programme-local-',ignore_cleanup_errors=True) as tmp:
    root=Path(tmp)
    os.environ.update(LOCALAPPDATA=tmp,APPDATA=tmp,SRB_MAIN_DATA_DIR=tmp)
    sys.argv[:]=[sys.argv[0],'--profile','ProgramaLocalLab']
    sys.path.insert(0,os.environ.get("SRB_TRIAL_ROOT",str(Path(__file__).resolve().parents[2])))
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
    e.system_settings['publicidad_enabled']=True
    ads=root/'cuñas';ads.mkdir()
    e.folder_fades=[dict(folder=str(root),name='Música',recursive=True,type='Música',enabled=True,out=.15,**{'in':0.}),
                    dict(folder=str(ads),name='Cuñas',recursive=True,type='Publicidad',enabled=True,out=.30,**{'in':.06})]
    e.fade_settings.update(overlap=5.,out=5.)
    bus=e.master_bus; fs=bus.sample_rate
    frequency=(317.,683.,1129.)
    paths=[root/'anterior.wav',ads/'primera.wav',ads/'segunda.wav']
    if a.return_to_playlist:
        paths.append(root/'siguiente.wav'); frequency+=(1553.,)
    durations=[2.2,2.2,3.,3.][:len(paths)]
    # Independent pilots plus exact-position edge markers. The voice fixture
    # is a distinguishable full-duration stand-in, with no silent tail to mask.
    rng=np.random.default_rng(94128); marker_n=round(.045*fs)
    markers=[rng.uniform(-1,1,marker_n)*.14 for _ in paths]
    tail_markers=[rng.uniform(-1,1,marker_n)*.14 for _ in paths[:-1]]
    tail_offset=round(1.81*fs)
    for i,(path,freq) in enumerate(zip(paths,frequency)):
        duration=durations[i]
        axis=np.arange(round(duration*fs))/fs
        y=.24*np.sin(2*np.pi*freq*axis)
        y[:marker_n]+=markers[i]
        if i<len(tail_markers): y[tail_offset:tail_offset+marker_n]+=tail_markers[i]
        sf.write(path,np.column_stack((y,y)),fs)
    w._playlist_replace([str(paths[0])]+([str(paths[-1])] if a.return_to_playlist else []),None,w.deck_principal_list,announce=False)
    w.list_tracks.setCurrentRow(0)
    events=[]; measured=[]; parameters=[]; capture=[]; lock=threading.Lock()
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
    timings=[]; durations_ad=[]
    import player
    original=player.AudioPlayerDeck.play_track
    def observe(deck,path,*args,**kw):
        if Path(path).parent==ads:
            durations_ad.append((Path(path).name,kw.get('duration_cap')))
            parameters.append((Path(path).name,round(1000*kw['fade_in']),round(1000*kw['fade_out']),callable(kw.get('earliest_pcm_at'))))
        return original(deck,path,*args,**kw)
    player.AudioPlayerDeck.play_track=observe
    if a.fixed_close:
        adruntime=w._publicidad_runtime_get()
        completed=adruntime.completed
        def note_complete(state,block,now):
            timings.append((state['actual_start'],time.monotonic(),state.get('close_at'),bool(state.get('closed'))))
            return completed(state,block,now)
        adruntime.completed=note_complete
    base=dt.datetime(2026,12,26,14,0,0)
    first_at=base+dt.timedelta(seconds=1)
    block=dict(actions=[])
    if a.fixed_close:
        block['duration_seconds']=3
    config=dict(spots=[dict(name=path.stem,path=str(path),enabled=True,
        scheduled_slots=dict(days=[base.weekday()],hours=[14],minutes=[0])) for path in paths[1:3]],
        block=block,times=[dict(name='Pauta sintética',days=str(base.weekday()+1),time='14:00:01',immediate=a.immediate)])
    w._publicidad_config=lambda:config
    w._publicidad_config_data=lambda:config
    start=time.monotonic()
    m.native_clock.now=lambda:base+dt.timedelta(seconds=time.monotonic()-start)
    m.native_clock.offset_us=lambda:0
    try:
        w._play_deck(1)
        w.clock_timer.start()
        while time.monotonic()<start+(8.1 if a.return_to_playlist else 5.15):
            app.processEvents();time.sleep(.002)
        w.clock_timer.stop()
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
        crosses=[round(1000*(duration-(stop-start)/fs),2) for duration,start,stop in zip(durations,chunks,chunks[1:])]
        print('ADVERTISING-PCM',json.dumps(dict(overlap_requests=measured,parameters=parameters,
            events=events,starts=chunks,cross_ms=crosses,duration_caps=durations_ad,close_timing=timings,native_pumped=bus._npumped_driver is not None)),flush=True)
        assert all(prev<next_ for prev,next_ in zip(chunks,chunks[1:])), chunks
        if a.immediate:
            step=round(.005*fs)
            axis=np.arange(step)/fs
            basis=np.array([fn(2*np.pi*freq*axis) for freq in frequency[:2]
                            for fn in (np.sin,np.cos)]).T
            ln=len(pcm)//step
            levels=np.linalg.norm((pcm[:ln*step].reshape(ln,step)@np.linalg.pinv(basis).T).reshape(ln,2,2),axis=2)
            end_of_handoff=min(ln,chunks[1]//step+round(.40*fs/step))
            window_lo=max(0,chunks[1]//step-30)
            old_audible=np.flatnonzero(levels[window_lo:end_of_handoff,0]>.010)+window_lo
            old_fading_until_ms=round((old_audible[-1]*step-chunks[1])*1000/fs,2) if len(old_audible) else None
            shared_ms=float(np.count_nonzero((levels[window_lo:end_of_handoff,0]>.025)
                            & (levels[window_lo:end_of_handoff,1]>.025))*step*1000/fs)
            print('ADVERTISING-IMMEDIATE',json.dumps(dict(old_audible_until_ms=old_fading_until_ms,
                  shared_pcm_ms=shared_ms,first_marker=int(chunks[1]),first_gate=gates[0] if gates else None)),flush=True)
            if not a.observe:
                assert parameters[0]==('primera.wav',60,300,True),parameters
                assert gates[0][2]==0 and gates[0][5] and not trimmed,(gates,trimmed)
                assert 130.<old_fading_until_ms<155. and 90.<shared_ms<145.,(old_fading_until_ms,shared_ms)
        if a.fixed_close:
            assert timings and timings[0][2:] == ('00:03',True), timings
            assert 2.87 <= timings[0][1] - timings[0][0] <= 3.16, timings
            assert durations_ad and durations_ad[0][1] == 3., durations_ad
            assert len(durations_ad)>1 and 0. < durations_ad[1][1] < 2., durations_ad
            assert not any(path == 'segunda.wav' for path,_,_ in measured), measured
        elif not a.observe and not a.immediate:
            assert not trimmed, trimmed
            assert parameters==[('primera.wav',60,300,True),('segunda.wav',60,300,True)],parameters
            assert all(abs(value-target)<=3 for value,target in zip(crosses,(150.,300.,300.) if a.return_to_playlist else (150.,300.))),crosses
    finally:
        w.clock_timer.stop();e.shutdown();logging.shutdown()
