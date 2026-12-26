"""PCM characterization of automatic Principal handoffs, with an isolated profile."""
from argparse import ArgumentParser
from pathlib import Path
import hashlib
import ctypes as ct
import queue
import json
import logging
import os
import sys
import tempfile
import threading
import time
from unittest.mock import patch

import numpy as np
import soundfile as sf
from PySide6.QtWidgets import QApplication

p = ArgumentParser(description=__doc__)
p.add_argument('route', choices=('principal',))
p.add_argument('--in', dest='fade_in', type=float, default=0.)
p.add_argument('--curve', choices=('linear','fast','log','power','smooth'), default='linear')
p.add_argument('--silence-db', type=int)
p.add_argument('--test-trim-edges', action='store_true', help='verify zero margin and folder threshold in encoder PCM')
p.add_argument('--fade-on-stop', action='store_true')
p.add_argument('--out', type=float, required=True)
p.add_argument('--overlap', type=float, required=True)
p.add_argument('--delay', type=float, default=0)
p.add_argument('--duration', type=float, default=7., help='fixture length; keep above 0.5 s')
p.add_argument('--cold', action='store_true')
p.add_argument('--long-local-mp3', action='store_true', help='exercise the local playlist reader over its PCM budget')
p.add_argument('--opening-pop', choices=('short', 'long'), help='one brief transient before the incoming music')
p.add_argument('--pop-control', action='store_true', help='prove that the known opening stall remains when the new rule does not apply')
p.add_argument('--protect-boundary', action='store_true', help='a planner event within the guard blocks early staging')
p.add_argument('--music-cue', type=float, help='verified cue in the disposable source file')
p.add_argument('--cue-floor', type=float, default=0., help='protected boundary before which no overlap is allowed')
p.add_argument('--emit-json', action='store_true', help='print a final JSON summary for Windows native tests')
p.add_argument('--expect-eof', action='store_true', help='verified marker cannot be used without crossing the protected boundary')
p.add_argument('--expect-marked-advance', type=float, default=.35, help='audible lead relative to a verified point, independent of --overlap')
p.add_argument('--expect-unmarked-lead', type=float, help='audible lead from EOF for unchanged unmarked files')
p.add_argument('--expect-nominal-overlap', type=float, help='unmarked overlap in seconds produced by the single global value')
p.add_argument('--omit-capture-blocks', action='store_true')
p.add_argument('--dual-capture', action='store_true')
p.add_argument('--stall-queue-reader', action='store_true')
p.add_argument('--deck-inputs', action='store_true')
p.add_argument('--hold-old-ingress-blocks', type=int, default=0)
p.add_argument('--warm-ingress-clock', action='store_true')
p.add_argument('--watch-unmarked',choices=('none','wait','early-control','cancel-control'),default='none')
p.add_argument('--queued', action='store_true', help='add the next Principal file to the real queue')
p.add_argument('--folder-subdir', action='store_true', help='put fixture files in a subfolder of the matching rule')
p.add_argument('--global-five', action='store_true', help='hold global exit and overlap at five seconds with folder override')
p.add_argument('--ready', action='store_true')
p.add_argument('--change-queue', action='store_true')
p.add_argument('--warm-change', action='store_true')
p.add_argument('--change-after-ms', type=int, default=650)
p.add_argument('--manual', action='store_true')
p.add_argument('--folder-type', choices=('Indicativo','Publicidad'))
p.add_argument('--nonmusic', action='store_true')
a=p.parse_args()
if a.duration <= .5:
    p.error('--duration must be greater than 0.5 s')

with tempfile.TemporaryDirectory(prefix='srb-player-overlap-') as tmp:
    root=Path(tmp)
    os.environ.update(LOCALAPPDATA=tmp, APPDATA=tmp, SRB_MAIN_DATA_DIR=tmp)
    sys.argv[:]=[sys.argv[0], '--profile', 'PlayerHandoffLab']
    sys.path.insert(0,os.environ.get('SRB_TRIAL_ROOT',str(Path(__file__).resolve().parents[2])))
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager, '_init_speech', lambda self: None):
        import main_app as m
    sys.excepthook=sys.__excepthook__
    import native_mixer
    import player
    from stream_encoder import encoder_manager
    for k in ('_startup_services','_start_configured_remote_server','_start_remote_services','_check_updates'):
        setattr(m.RadioAutomationMainWindow,k,lambda *_,**__:None)
    if sys.platform != 'win32':
        m.NativeBusQueue.open=classmethod(lambda cls,frames,cap:cls(native_mixer._lib,frames,cap))
    m.accessibility.speak_player=lambda *_,**__:None
    app=QApplication([]); w=m.RadioAutomationMainWindow(); e=w.audio_engine
    for timer in ('clock_timer','_presenter_timer','_tone_timer'):
        getattr(w,timer).stop()
    encoder_manager.stop_auto_connect()
    if a.protect_boundary:
        w._event_due_soon = lambda *_: True
    if a.cold:
        w._offer_playlist_audio = lambda *_, **__: False
        m.preload_audio_file = lambda *_: None
        if a.long_local_mp3:
            w._hourly_pcm_release = lambda *_, **__: None  # Previous late-dispatch control.
    lock=threading.Lock(); pcm=[]; received=[]; recorded=[]; omitted=[]
    received_blocks=[]; audit_queue=[]; seq_context=threading.local()
    tape=None; submit_events={}; first_source_attaches={}
    old_sid,new_sid=(d.source_id for d in e.principal_decks)
    def bind(lib,name,result,*args):
        fn=getattr(lib,name); fn.restype=result; fn.argtypes=list(args); return fn
    if a.dual_capture:
        from native_cycle import NativeCycleDriver
        f32=ct.POINTER(ct.c_float); u64=ct.c_ulonglong; lib=native_mixer._lib
        arm=lib.srb_lab_bus_arm; arm.argtypes=[ct.c_void_p,ct.c_uint]; arm.restype=ct.c_int
        take=lib.srb_lab_bus_take; take.argtypes=[ct.c_void_p,f32,ct.c_uint,ct.POINTER(u64)]; take.restype=ct.c_int
        snap=lib.srb_lab_bus_snapshot; snap.argtypes=[ct.c_void_p,f32,ct.c_uint,ct.POINTER(u64)]; snap.restype=u64
        if a.deck_inputs:
            ptr=ct.c_void_p; ui=ct.c_uint; d64=ct.POINTER(ct.c_double)
            create=bind(lib,'srb_lab_deck_create',ptr,ct.c_char_p,ct.c_char_p,ui,ui)
            release_tape=bind(lib,'srb_lab_deck_destroy',None,ptr)
            attach_tape=bind(lib,'srb_lab_deck_attach',None,ptr,ct.c_int,ptr)
            read_tape=bind(lib,'srb_lab_deck_read',ui,ptr,f32,f32,d64,ui)
            tape=create(old_sid.encode(),new_sid.encode(),e.master_bus.block_size,512)
            assert tape
            attach_queue=NativeCycleDriver.attach_queue
            def track_attach(driver,sid,q,layer=0):
                result=attach_queue(driver,sid,q,layer)
                if layer==0 and sid in (old_sid,new_sid) and sid not in first_source_attaches:
                    first_source_attaches[sid]=(time.perf_counter()*1000,read_tape(tape,None,None,None,0),q.frames)
                return result
            NativeCycleDriver.attach_queue=track_attach
        original_attach=NativeCycleDriver.attach_output
        def attach(driver,name,q):
            if name=='encoder:fixture':
                if not audit_queue:
                    assert arm(q.handle,512)
                    audit_queue.append(q)
                elif audit_queue[0] is not q:
                    raise AssertionError('fixture queue replaced')
                if tape: attach_tape(driver._h,driver._dests[name],tape)
            return original_attach(driver,name,q)
        def get(q,timeout):
            block=np.empty((q.frames,2),dtype=np.float32); seq=u64()
            status=take(q.handle,block.ctypes.data_as(f32),max(0,min(0xffffffff,round(timeout*1000))),ct.byref(seq))
            if not status: raise queue.Empty
            seq_context.seq=seq.value
            return block if status==1 else None
        NativeCycleDriver.attach_output=attach
        m.NativeBusQueue.get=get

    def dual_metrics():
        assert len(audit_queue)==1 and received_blocks
        q=audit_queue[0]; before=np.empty((512,q.frames,2),dtype=np.float32); evictions=u64()
        total=snap(q.handle,before.ctypes.data_as(f32),512,ct.byref(evictions))
        ids=[row[0] for row in received_blocks]
        assert ids==sorted(set(ids)) and 0<ids[0] <= ids[-1] <= total <= len(before), (ids,total)
        # The snapshot may include a final block still in flight. Compare only
        # through the last drained block and exclude at most startup silence.
        startup=ids[0]-1
        assert startup < 8 and not np.any(before[:startup]), (startup,ids[0])
        first,last=ids[0],ids[-1]
        bad=[sid for sid, block, kept in received_blocks if not np.array_equal(before[sid-1],block)]
        lost=sorted(set(range(first,last+1)).difference(ids))
        missing_capture=[sid for sid,block,kept in received_blocks if not kept]
        pre=before[first-1:last,:,0].reshape(-1)
        summary=dict(pre_ids=[first,last], drained_ids=ids, missing_before_drain=lost,
                     missing_after_drain=missing_capture, pcm_mismatch_ids=bad,
                     native_evictions=evictions.value, trailing_not_compared=total-last)
        return pre,summary
    class Sink:
        _op_lock=threading.RLock(); id='fixture'; is_connected=True; processed=True
        volume=100; auto_connect=False; send_metadata=False
        def send_audio(self,x,*_,**__):
            with lock:
                now=time.perf_counter()
                received.append((now,len(x)))
                position=len(received)
                keep=not (a.omit_capture_blocks and 55 <= position < 57)
                seq=getattr(seq_context,'seq',0) if a.dual_capture else position
                if a.dual_capture:
                    received_blocks.append((seq,x.copy(),keep))
                if keep:
                    recorded.append((now,len(x),seq))
                    pcm.append(x[:,0].copy())
                else:
                    omitted.append(len(x))
            # Separate positive control: block the real drain, not the audio
            # pump, so the native queue itself must evict numbered blocks.
            if a.stall_queue_reader and position==52:
                time.sleep(.26)
        def disconnect(self,*_,**__): pass
    sink=Sink(); encoder_manager.encoders=[sink]
    encoder_manager.send_audio=lambda wet,**_: sink.send_audio(wet)
    orig_wait=threading.Event.wait
    if tape:
        def cycle_count(): return read_tape(tape,None,None,None,0)
        prod=e.master_bus.submit_audio
        arms=[]; arm_ingress=e.master_bus.arm_local_ingress
        def track_arm(a_src,b_src,offset):
            result=arm_ingress(a_src,b_src,offset)
            arms.append((a_src,b_src,offset,result,cycle_count()))
            return result
        e.master_bus.arm_local_ingress=track_arm
        def track_submit(sid,block,*aa,**kw):
            first=sid in (old_sid,new_sid) and sid not in submit_events
            if not first: return prod(sid,block,*aa,**kw)
            at=time.perf_counter()*1000; block_n=cycle_count()
            if sid==old_sid and a.hold_old_ingress_blocks:
                until=time.perf_counter()+.35
                while (cycle_count()<block_n+a.hold_old_ingress_blocks or time.perf_counter()*1000-at<60) and time.perf_counter()<until:
                    time.sleep(.001)
            pre_push_at=time.perf_counter()*1000; pre_push_n=cycle_count()
            result=prod(sid,block,*aa,**kw)
            submit_events[sid]=[at,block_n,pre_push_at,pre_push_n,time.perf_counter()*1000,cycle_count(),len(block)]
            return result
        e.master_bus.submit_audio=track_submit
    try:
        fs=e.master_bus.sample_rate
        folder=root/'regla-personalizada' if a.folder_type else root
        folder.mkdir(exist_ok=True)
        media = folder/'subcarpeta' if a.folder_subdir else folder
        media.mkdir(exist_ok=True)
        first, second, spare = media/'old.wav', media/'new.wav', media/'spare.wav'
        if a.long_local_mp3:
            second = second.with_suffix('.mp3')
            m.audio_config.performance_profile = 'balanced'
        duration=a.duration
        t=np.arange(round(duration*fs))/fs
        length=round(.06*fs)
        rng=np.random.default_rng(93)
        edge1=.18*rng.standard_normal(length)
        edge2=.18*rng.standard_normal(length)
        edge0=.18*rng.standard_normal(length)
        x1=.29*np.sin(2*np.pi*317*t); x1[:length]+=edge0; x1[-length:]+=edge1
        x2=.29*np.sin(2*np.pi*1031*t); x2[:length]+=edge2
        if a.test_trim_edges:
            assert a.route == 'principal' and a.folder_type and a.silence_db == -20 and not a.fade_in
            # Deliberate non-window-aligned edges. Main signal peaks above
            # both thresholds; quiet opening only clears the folder threshold.
            x1[-round(.237 * fs):] = 0
            x2[:round(.213 * fs)] = 0
            x2[round(.213 * fs):round(.413 * fs)] *= .14
        if a.opening_pop:
            quiet_at = .220 if a.opening_pop == 'short' else 1.8
            x2[:round(quiet_at * fs)] = 0
            start, stop = round(.030 * fs), round(.043 * fs)
            x2[start:stop] = .09 * np.sin(2*np.pi*137*t[:stop-start])
        for file,x in ((first,x1),(second,x2),(spare,-x2)):
            if a.long_local_mp3 and file == second:
                x = np.resize(x, 65 * fs)  # >16 MiB of decoded, stereo float32 PCM.
            sf.write(file,np.column_stack((x,x)),fs)
            if a.long_local_mp3 and file == second:
                info = sf.info(file)
                assert info.frames * info.channels * 4 > 16 * 2**20
                assert file.stat().st_size < 8 * 2**20
        if a.music_cue is not None:
            from fade_handoff import CUE_FILE_NAME, cue_for_path, load_verified_cues
            assert 0 < a.overlap < a.music_cue < duration
            manifest = root / CUE_FILE_NAME
            manifest.write_text(json.dumps({'version': 1, 'media': [{
                'path': str(first), 'sha256': hashlib.sha256(first.read_bytes()).hexdigest(),
                'point_seconds': a.music_cue, 'protected_until_seconds': a.cue_floor,
            }]}), encoding='utf-8')
            e.verified_music_cues = load_verified_cues(manifest)
            cue = cue_for_path(e.verified_music_cues, str(first))
            assert cue and cue.matches(first), 'The exact outgoing fixture did not load its marker'
        e.time_announcement_enabled=False; e.toks_settings['enabled']=False
        e.fade_settings.update(enabled=True,curve=a.curve,**{'in':a.fade_in,'out':5. if a.global_five else a.out,
                                                              'overlap':5. if a.global_five else a.overlap},
                               trim_silence=a.silence_db is not None, silence_db=a.silence_db or -50, fade_on_stop=a.fade_on_stop)
        if a.folder_type:
            e.folder_fades=[dict(folder=str(folder),name='Regla de ensayo',type=a.folder_type,recursive=True,enabled=True,**{'in':0.,'out':a.out,'overlap':a.overlap})]
        if a.test_trim_edges:
            e.fade_settings['silence_margin_ms'] = 0
            e.folder_fades[0]['silence_db'] = -45
        if a.opening_pop:
            e.fade_settings['silence_margin_ms'] = 0
            if a.pop_control:
                track_kind = e.track_type
                e.track_type = lambda path: 'Indicativo' if path == str(second) else track_kind(path)
        w._playlist_replace([str(first), str(second), str(spare)], None, w.deck_principal_list, announce=False)
        if a.nonmusic:
            track_type=e.track_type
            e.track_type=lambda path: 'Publicidad' if str(path)==str(second) else track_type(path)
        original_open=player.sf.SoundFile; original_play=player.AudioPlayerDeck.play_track
        trace=[]; t0=time.monotonic(); delayed=set()
        unmarked_release=[]
        unmarked_deadlines=[]
        incoming_submit=[]
        observed_wait=[]
        if a.watch_unmarked != 'none':
            assert a.expect_unmarked_lead is not None
            # Inspect only the unmarked incoming handoff wait; never wrap an audio submit.
            def watched_wait(event, timeout=None):
                frame=sys._getframe(1)
                wait_helper=frame.f_globals is player.__dict__ and frame.f_code.co_name=='_wait_for_pcm_entry'
                deck_frame=frame.f_back if wait_helper else frame
                local=deck_frame.f_locals if deck_frame.f_code.co_name=='_run' and deck_frame.f_globals is player.__dict__ else {}
                if (local.get('stop_requested') is not event or local.get('file_path')!=str(second)
                    or local.get('entry_at') is None or local.get('earliest_pcm_at') != local['entry_at']
                    or local.get('timeline') is not None):
                    return orig_wait(event,timeout)
                deadline=local['entry_at']
                started=time.monotonic()
                sabotage=(not observed_wait and a.watch_unmarked in ('early-control','cancel-control'))
                adjusted=max(0.0, timeout-.035) if sabotage else timeout
                result=orig_wait(event,adjusted)
                if sabotage and a.watch_unmarked=='cancel-control':
                    event.set()
                    result=orig_wait(event,0)
                observed_wait.append(dict(to_deadline_ms=(deadline-started)*1000,
                    returned_ms=(time.monotonic()-deadline)*1000,timeout_ms=timeout*1000,
                    used_ms=adjusted*1000,interrupted=result))
                return result
            threading.Event.wait=watched_wait

        if a.expect_unmarked_lead is not None:
            release = w._file_transition_release
            def inspect_release(outgoing, incoming, token, overlap, fallback):
                result = release(outgoing, incoming, token, overlap, fallback)
                if outgoing.current_track == str(first):
                    unmarked_deadlines.append(fallback)
                    unmarked_release.append((outgoing.cue_anchor_from_eof(token),
                        round((outgoing.first_submit_at + outgoing.duration_seconds - fallback)*1000),
                        result is fallback))
                return result
            w._file_transition_release = inspect_release
        def play(deck,path,*args,**kwargs):
            trace.append(('play',Path(path).name,round((time.monotonic()-t0)*1000),kwargs.get('earliest_pcm_at') is not None,
                          tuple(kwargs.get(k) for k in ('fade_in','fade_out','overlap','fade_curve','trim_silence','silence_db'))))
            if a.expect_unmarked_lead is not None and str(path)==str(second):
                on_first = kwargs.get('on_first_pcm')
                def first_pcm(token, when):
                    incoming_submit.append(when)
                    if on_first is not None:
                        on_first(token, when)
                kwargs['on_first_pcm'] = first_pcm
            return original_play(deck,path,*args,**kwargs)
        def open_file(path,*args,**kwargs):
            if str(path)==str(second):
                trace.append(('open',Path(path).name,round((time.monotonic()-t0)*1000),threading.current_thread().name))
                thread=threading.current_thread().name
                if ('_run' in thread or 'preparar-audio-local' in thread or a.warm_change) and thread not in delayed:
                    delayed.add(thread)
                    time.sleep(a.delay)
            return original_open(path,*args,**kwargs)
        from scheduled_audio_prep import ScheduledAudioPrep
        preload = ScheduledAudioPrep._load
        def prepare(path, **kwargs):
            if a.long_local_mp3 and path == str(second):
                trace.append(('prepare', second.name, round((time.monotonic()-t0)*1000), kwargs))
            return preload(path, **kwargs)
        if tape and (a.hold_old_ingress_blocks or a.warm_ingress_clock):
            spin=time.perf_counter()+1.5
            while cycle_count()<4 and time.perf_counter()<spin:
                app.processEvents(); time.sleep(.002)
            assert cycle_count()>=4,'encoder PCM clock did not start'
        with (patch.object(player.sf,'SoundFile',open_file), patch.object(player.AudioPlayerDeck,'play_track',play),
              patch.object(ScheduledAudioPrep,'_load',staticmethod(prepare))):
            if a.change_queue:
                w._priority_queue = [(1, str(spare))]
            elif a.queued:
                w._priority_queue = [(1, str(second))]
            w.list_tracks.setCurrentRow(0); w.deck_principal_list.setCurrentRow(0)
            w._play_deck(1)
            from PySide6.QtCore import QTimer, Qt
            if a.manual:
                def enter():
                    trace.append(('manual', a.route, round((time.monotonic()-t0)*1000), True))
                    w.list_tracks.setCurrentRow(1)
                    w._play_deck(1)
                QTimer.singleShot(1700, enter)
            if a.change_queue:
                def change():
                    trace.append(('queue-change',str(a.route),round((time.monotonic()-t0)*1000),a.warm_change))
                    origin=1
                    if not a.warm_change:
                        w._priority_queue=[(origin,str(second))]
                        return
                    w._priority_queue.append((origin,str(second)))
                    focus=w.list_tracks
                    with patch.object(QApplication,'focusWidget',return_value=focus), patch.object(w,'_marked_paths',return_value=[str(spare)]):
                        w._unqueue_marked()
                change_timer=QTimer(w)
                change_timer.setSingleShot(True)
                change_timer.setTimerType(Qt.PreciseTimer)
                change_timer.timeout.connect(change)
                change_timer.start(a.change_after_ms)
            if a.ready:
                until_ready=time.monotonic()+1
                while player._preload_busy and time.monotonic()<until_ready:
                    app.processEvents(); time.sleep(.003)
                if not player._preload_cache or Path(player._preload_cache[0][0])!=second:
                    player.preload_audio_file(str(second))
            until=time.monotonic()+duration+.9+a.delay
            while time.monotonic()<until:
                app.processEvents(); time.sleep(.003)
        with lock:
            x=np.concatenate(pcm); timing=list(recorded); arrival=list(received); removed=list(omitted)
            timestamps=np.array([row[0] for row in arrival])
            upstream,dual=dual_metrics() if a.dual_capture else (None,None)
        stats=dict(e.master_bus._physical_queue_drops)
        assert not a.omit_capture_blocks or len(removed)==2,removed
        assert [z[1] for z in trace if z[0]=='play'][:2]==[first.name,second.name], trace
        if a.change_queue:
            assert not any(z[0]=='play' and z[1]==spare.name for z in trace), trace
        assert e.master_bus._ndriver is not None and e.master_bus._npumped_driver is not None
        n=round(fs*.01); phases=2*np.pi*np.arange(n)[:,None]*np.array([317,1031])[None,:]/fs
        basis=np.column_stack((np.sin(phases),np.cos(phases)))
        blocks=x[:len(x)//n*n].reshape(-1,n)
        fit=blocks@np.linalg.pinv(basis).T
        levels=np.hypot(fit[:,:2],fit[:,2:])
        def track_run(channel):
            level=levels[:,channel]
            runs=np.flatnonzero(np.diff(np.r_[False,level>.04,False])).reshape(-1,2)
            return next((int(lo),int(hi)) for lo,hi in runs if hi-lo>=8)
        old_on,old_off=track_run(0)
        if a.watch_unmarked=='cancel-control':
            wanted=round(1000*a.expect_unmarked_lead)
            assert unmarked_release==[(None,wanted,True)]
            assert observed_wait and observed_wait[-1]['interrupted'] and observed_wait[-1]['returned_ms']<0,observed_wait
            assert not incoming_submit and float(np.max(levels[:,1]))<.04,(incoming_submit,np.max(levels[:,1]))
            assert (old_off-old_on)*10 >= duration*1000-110,(old_on,old_off)
            print('UNMARKED-METRICS',json.dumps(dict(cancelled=True,watch=a.watch_unmarked,wait=observed_wait,
                first_pcm=False,outgoing_duration_ms=(old_off-old_on)*10,exact_release=True,
                input_gate_calls=arms if tape else None)),flush=True)
            sys.exit(0)
        new_on,new_off=track_run(1)
        def quiet_run_at_handoff():
            lo = max(0, (min(old_off, new_on) - 4) * n)
            hi = (max(old_off, new_on) + 4) * n
            quiet = np.abs(x[lo:hi]) < 1.e-7
            edges = np.flatnonzero(np.diff(np.r_[False, quiet, False])).reshape(-1, 2)
            return max((int(end-begin) for begin, end in edges), default=0)
        entrant = next(z for z in trace if z[0] == 'play' and z[1] == second.name)
        if a.protect_boundary:
            assert not entrant[3], trace
            print('PASS near planner event: no early staging with zero configured overlap', flush=True)
        if a.opening_pop:
            measured = quiet_run_at_handoff()
            if a.pop_control:
                assert measured >= int((.13 if a.opening_pop == 'short' else 1.7) * fs), (measured, trace)
            else:
                assert entrant[3] and measured <= 1, (measured, trace)
            print(f'PASS opening pop {a.opening_pop}: control={a.pop_control}, quiet_frames={measured}', flush=True)
        if a.long_local_mp3 and not a.opening_pop:
            gap = (new_on - old_off) * 10
            opens = [z for z in trace if z[0] == 'open' and '_run' in z[3]]
            prepared = [z for z in trace if z[0] == 'prepare' and z[3].get('detached_stream')]
            quiet_frames = quiet_run_at_handoff()
            if a.cold:
                assert not prepared and opens and quiet_frames >= int(.15 * fs), (gap, quiet_frames, trace)
            else:
                # Permit a single zero sample at a tone zero crossing, not silence.
                assert prepared and not opens and quiet_frames <= 1, (gap, quiet_frames, trace)
            print(f'PASS long local MP3 cold={a.cold}: gap_ms={gap}, quiet_frames={quiet_frames}, queued={a.queued}', flush=True)
        if a.test_trim_edges:
            # Use the actual captured stream, not estimated duration. Inspect
            # the quiet section separately so a lost soft intro cannot pass.
            strong = np.flatnonzero(levels[:,1] > .12)[0]
            floor = np.flatnonzero((levels[:,1] > .015) & (levels[:,1] < .065))
            quiet = floor[(floor >= old_off - 15) & (floor < strong)]
            assert len(quiet) >= 16, (quiet, old_off, new_on, trace)
            gap_ms = (int(quiet[0]) - old_off) * 10
            assert -max(40, round(a.overlap * 1000) + 20) <= gap_ms <= 40, (gap_ms, old_off, quiet, trace)
            print('PASS recorte en PCM de Lista Principal: pausas de origen de 237/213 ms; distancia entre tonos',
                  gap_ms, 'ms, introducción suave preservada', len(quiet)*10, 'ms', flush=True)
            sys.exit(0)
        if a.ready and not a.change_queue and a.overlap>0:
            assert not any(z[0]=='open' and '_run' in z[3] for z in trace),trace
        def locate(marker,lo,hi,signal=x):
            lo=max(lo,0); hi=min(hi,len(signal)-len(marker)+1)
            if lo>=hi: return None
            local=signal[lo:hi+len(marker)-1]
            corr=np.correlate(local,marker,mode='valid')
            mx=int(np.argmax(corr))
            match=local[mx:mx+len(marker)]
            norm=np.linalg.norm(match)*np.linalg.norm(marker)
            quality=float(corr[mx]/norm) if norm else 0
            return lo+mx,round(quality,3)
        start_old=locate(edge0,(old_on-5)*n,(old_on+5)*n)
        source_end=start_old[0]+round(duration*fs)
        end_marker=locate(edge1,source_end-length-15*n,source_end-length+15*n)
        start_marker=locate(edge2,(new_on-5)*n,(new_on+2)*n)
        pcm_overlap=None
        if min(end_marker[1],start_marker[1])>=.07:
            pcm_overlap=round(1000*(end_marker[0]+length-start_marker[0])/fs)
        if dual is not None:
            delay_frames=(len(dual['missing_before_drain'])+len(dual['missing_after_drain']))*int(e.master_bus.block_size)
            u0=locate(edge0,(old_on-5)*n,(old_on+5)*n,upstream)
            u1=locate(edge1,u0[0]+round(duration*fs)-length-15*n,
                      u0[0]+round(duration*fs)-length+15*n,upstream)
            u2=locate(edge2,(new_on-5)*n+delay_frames,(new_on+2)*n+delay_frames,upstream)
            assert u0[1]>=.2 and min(u1[1],u2[1])>=.07, (u0,u1,u2)
            dual.update(pre_nominal_overlap_ms=round(1000*(u0[0]+round(duration*fs)-u2[0])/fs),
                        pre_marker_overlap_ms=round(1000*(u1[0]+length-u2[0])/fs),
                        pre_tail_deficit_ms=round(1000*(u0[0]+round(duration*fs)-u1[0]-length)/fs),
                        pre_markers=[u0,u1,u2])
        ingress=None
        if tape:
            fsblock=int(e.master_bus.block_size)
            old_input=np.empty(512*fsblock,dtype=np.float32)
            new_input=np.empty_like(old_input)
            times=np.empty(512,dtype=np.float64)
            count=read_tape(tape,old_input.ctypes.data_as(f32),new_input.ctypes.data_as(f32),times.ctypes.data_as(d64),512)
            first,last=dual['pre_ids']; assert last<=count<=512,(count,first,last)
            start=(first-1)*fsblock; stop=last*fsblock
            astream=old_input[start:stop]; bstream=new_input[start:stop]
            u0,u1,u2=dual['pre_markers']
            i0=locate(edge0,u0[0]-3*fsblock,u0[0]+3*fsblock,astream)
            i1=locate(edge1,u1[0]-3*fsblock,u1[0]+3*fsblock,astream)
            i2=locate(edge2,u2[0]-3*fsblock,u2[0]+3*fsblock,bstream)
            assert i0[1]>=.2 and min(i1[1],i2[1])>=.07,(i0,i1,i2)
            deck_overlap=round(1000*(i1[0]+length-i2[0])/fs)
            def ingress_row(sid,mark):
                idx=(mark+start)//fsblock
                submit=submit_events[sid]; attached=first_source_attaches.get(sid)
                return dict(block=idx+1,frame=(mark+start)%fsblock,submit_block=submit[1],
                            push_block=submit[3],post_push_block=submit[5],
                            attach_block=attached[1] if attached else None,
                            queued_frames_when_attached=attached[2] if attached else None,
                            controlled_hold_ms=round(submit[2]-submit[0],3),
                            mixer_after_submit_ms=round(times[idx]-submit[0],3),
                            mixer_after_push_ms=round(times[idx]-submit[2],3))
            ingress=dict(old=ingress_row(old_sid,i0[0]),new=ingress_row(new_sid,i2[0]),
                         old_tail_block=(i1[0]+length+start)//fsblock+1,
                         input_overlap_ms=deck_overlap, input_markers=[i0,i1,i2], gates=arms,
                         same_marker_frames=[i0[0]==u0[0],i1[0]==u1[0],i2[0]==u2[0]])
        level=np.median(levels[old_on+20:old_on+50,0]); stable=np.flatnonzero(levels[old_on:old_off,0]>.95*level)
        ramp=round((source_end-(old_on+stable[-1])*n)*1000/fs) if len(stable) else None
        nominal_overlap=round(1000*(source_end-start_marker[0])/fs) if min(start_old[1],start_marker[1])>=.2 and not a.manual else None
        if a.music_cue is not None:
            wanted = 0 if a.expect_eof else round(1000 * (duration - a.music_cue + a.expect_marked_advance))
            assert nominal_overlap is not None and abs(nominal_overlap - wanted) <= 2, (wanted, nominal_overlap, trace)
        if a.expect_unmarked_lead is not None:
            wanted = round(1000 * a.expect_unmarked_lead)
            assert a.music_cue is None and unmarked_release == [(None, wanted, True)], (wanted, unmarked_release, trace)
            # This route wakes a Python worker against monotonic time, not an
            # armed PCM boundary. Check its exact deadline above, measure time
            # from that deadline to the first PCM submit, and allow one 1024
            # frame block plus 10 ms of measurement slack around that edge.
            # A long host delay cannot mask a regression: cap it independently.
            deadline, = unmarked_deadlines
            submitted_at, = incoming_submit
            submit_late_ms = round(1000 * (submitted_at - deadline))
            # Independent tail witness before any existing assertion: quantify whether
            # the nominal duration disagrees with the position of the audible tail.
            offsets=np.cumsum([0]+[j[1] for j in timing]); phases=[]; edges=[]
            for i,(stamp,count,seq) in enumerate(timing):
                base=offsets[i]
                if base<start_old[0]+round(.10*fs) or base+count>source_end-round(.18*fs):
                    continue
                wave=x[base:base+count]
                phase=(wave@np.exp(-2j*np.pi*317*np.arange(count)/fs))/count
                if abs(phase)>.08:
                    phases.append((base,seq,count,phase,stamp))
            for former,new in zip(phases,phases[1:]):
                offset=new[0]-former[0]
                angle=float(np.angle(np.exp(1j*(np.angle(new[3])-np.angle(former[3])-2*np.pi*317*offset/fs))))
                if abs(angle)>.20:
                    edges.append(dict(ms=round(1000*(new[0]-start_old[0])/fs,2),radians=round(angle,4),
                                      arrival_gap_ms=round(1000*(new[4]-former[4]),2),
                                      capture_seq_step=new[1]-former[1]))
            markers=dict(old_start=list(start_old),old_end=list(end_marker),new_start=list(start_marker))
            arrival_gaps=[round(float(x),2) for x in np.diff(timestamps)*1000 if x>40]
            metrics=dict(delay_ms=submit_late_ms,nominal_overlap_ms=nominal_overlap,wanted_ms=wanted,
                         exact_release=unmarked_release==[(None,wanted,True)],watch=a.watch_unmarked,
                         wait=observed_wait,process=trace,marker_overlap_ms=pcm_overlap,markers=markers,
                         tail_deficit_ms=round(1000*(source_end-(end_marker[0]+length))/fs),
                         pre_handoff_phase_edges=edges,capture_omitted_frames=removed,
                         captured_arrival_gaps_ms=arrival_gaps,encoder_queue_drops=stats.get('encoder:fixture'),
                         native_encoder_attached='encoder:fixture' in e.master_bus._ndriver_out_attached,
                         block_size=int(e.master_bus.block_size),sample_rate=int(fs),dual=dual,ingress=ingress)
            print('UNMARKED-METRICS',json.dumps(metrics),flush=True)
            if a.watch_unmarked!='none':
                assert observed_wait, observed_wait
            assert -1 <= submit_late_ms <= 40, (submit_late_ms, trace)
            one_block_ms = int(np.ceil(1024*1000/fs))
            assert (nominal_overlap is not None and 0 < nominal_overlap and
                    abs(nominal_overlap + submit_late_ms - wanted) <= one_block_ms + 10), (
                        wanted, nominal_overlap, submit_late_ms, one_block_ms, trace)
            print('PASS sin punto: solicitud exacta, ruta antigua intacta; PCM', nominal_overlap,
                  'ms, primera entrega al mezclador', submit_late_ms, 'ms después del plazo', flush=True)
        if a.expect_nominal_overlap is not None:
            wanted = round(1000 * a.expect_nominal_overlap)
            one_block_ms = int(np.ceil(1024*1000/fs))
            assert a.music_cue is None and nominal_overlap is not None and abs(nominal_overlap - wanted) <= one_block_ms + 40, (wanted, nominal_overlap, trace)
            print('PASS un solo valor global: salida', a.out, 's, solape medido', nominal_overlap, 'ms, esperado', wanted, flush=True)
        print('PROBE',a.route,'manual',a.manual,'in_s',a.fade_in,'curve',a.curve,'silence_db',a.silence_db,'out_s',a.out,'overlap_s',a.overlap,'open_delay_s',a.delay,
              'overlap_pcm_ms',pcm_overlap,'start_vs_nominal_end_overlap_ms',nominal_overlap,'threshold_overlap_ms',(old_off-new_on)*10,
              'fade_begin_95pct_ms_before_nominal_end',ramp,'markers',end_marker,start_marker,'runs',old_on,old_off,new_on,new_off,'trace',trace,flush=True)
        if a.emit_json:
            outgoing_settings = next(row[4] for row in trace if row[0] == 'play')
            print(json.dumps(dict(nominal_overlap_ms=nominal_overlap, outgoing_ramp_ms=ramp,
                                  outgoing_settings=outgoing_settings)), flush=True)
    finally:
        if a.watch_unmarked != 'none':
            threading.Event.wait=orig_wait
        encoder_manager.encoders=[]
        try:
            e.shutdown()
            if tape: release_tape(tape)
        finally:
            logging.shutdown()
