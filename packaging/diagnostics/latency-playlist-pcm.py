"""PCM characterization of automatic Principal handoffs, with an isolated profile."""
from argparse import ArgumentParser
from pathlib import Path
import hashlib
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
p.add_argument('--first-ingress-hold-ms', type=int)
p.add_argument('--short-fade-study', choices=('tonal','music-like','matched','opposed'))
p.add_argument('--emit-json', action='store_true', help='print a final JSON summary for Windows native tests')
p.add_argument('--expect-eof', action='store_true', help='verified marker cannot be used without crossing the protected boundary')
p.add_argument('--expect-marked-advance', type=float, default=.35, help='audible lead relative to a verified point, independent of --overlap')
p.add_argument('--expect-unmarked-lead', type=float, help='audible lead from EOF for unchanged unmarked files')
p.add_argument('--expect-nominal-overlap', type=float, help='unmarked overlap in seconds produced by the single global value')
p.add_argument('--queued', action='store_true', help='add the next Principal file to the real queue')
p.add_argument('--folder-subdir', action='store_true', help='put fixture files in a subfolder of the matching rule')
p.add_argument('--global-five', action='store_true', help='hold global exit and overlap at five seconds with folder override')
p.add_argument('--ready', action='store_true')
p.add_argument('--change-queue', action='store_true')
p.add_argument('--warm-change', action='store_true')
p.add_argument('--change-after-ms', type=int, default=650)
p.add_argument('--manual', action='store_true')
p.add_argument('--control-clock-only', action='store_true', help='recreate the old unmarked Indicativo path only')
p.add_argument('--folder-type', choices=('Música','Indicativo','Publicidad'))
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
    lock=threading.Lock(); pcm=[]
    class Sink:
        _op_lock=threading.RLock(); id='fixture'; is_connected=True; processed=True
        volume=100; auto_connect=False; send_metadata=False
        def send_audio(self,x,*_,**__):
            with lock: pcm.append(x[:,0].copy())
        def disconnect(self,*_,**__): pass
    sink=Sink(); encoder_manager.encoders=[sink]
    encoder_manager.send_audio=lambda wet,**_: sink.send_audio(wet)
    ingress=[]; incoming_pcm=[]
    if a.first_ingress_hold_ms is not None:
        assert a.short_fade_study=='music-like' and a.first_ingress_hold_ms>=0
        assert sys.platform=='win32' and os.environ.get('RUNNER_ENVIRONMENT')=='github-hosted'
        incoming=e.principal_decks[1].source_id
        original_submit=e.master_bus.submit_audio
        def measure_and_hold(source_id, audio_chunk, *args, **kwargs):
            if source_id!=incoming or audio_chunk is None or not len(audio_chunk):
                return original_submit(source_id,audio_chunk,*args,**kwargs)
            if len(incoming_pcm)<14:
                incoming_pcm.append(np.asarray(audio_chunk)[:,0].copy())
            if ingress:
                return original_submit(source_id,audio_chunk,*args,**kwargs)
            entered=time.perf_counter_ns()
            row=dict(thread=threading.current_thread().name,requested_ms=a.first_ingress_hold_ms,
                     frames=len(audio_chunk)); ingress.append(row)
            if a.first_ingress_hold_ms:
                wall=entered+a.first_ingress_hold_ms*1000000
                while True:
                    remaining=wall-time.perf_counter_ns()
                    if remaining<=0: break
                    time.sleep(remaining/1e9)
            actual=time.perf_counter_ns()
            result=original_submit(source_id,audio_chunk,*args,**kwargs)
            row.update(gate_ms=round((actual-entered)/1e6,3),submit_ms=round((time.perf_counter_ns()-actual)/1e6,3))
            return result
        e.master_bus.submit_audio=measure_and_hold
    if a.control_clock_only:
        assert a.folder_type == 'Indicativo'
        w._direct_local_playlist_cross_track = w._direct_local_music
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
        if a.short_fade_study in ('matched','opposed','music-like'):
            # Keep low-level independent pilots and onset markers while the main
            # signal tests cancellation or independent harmonic envelopes.
            x1=.08*np.sin(2*np.pi*317*t); x2=.08*np.sin(2*np.pi*1031*t)
            if a.short_fade_study == 'music-like':
                x1+=(.6+.4*np.square(np.sin(2*np.pi*2.3*t)))*sum(q*np.sin(2*np.pi*f*t) for f,q in ((145,.17),(449,.09),(1181,.035)))
                x2+=(.6+.4*np.square(np.cos(2*np.pi*3.7*t)))*sum(q*np.sin(2*np.pi*f*t) for f,q in ((183,.14),(557,.11),(1531,.035)))
            else:
                sign = 1 if a.short_fade_study == 'matched' else -1
                carrier_hz=220
                aligned=t + duration - a.overlap
                x1+=.27*np.sin(2*np.pi*carrier_hz*t)
                x2+=sign*.27*np.sin(2*np.pi*carrier_hz*aligned)
            x1[:length]+=edge0;x1[-length:]+=edge1
            marker_offset=round(.070*fs) if a.fade_in and a.first_ingress_hold_ms is not None else 0
            x2[marker_offset:marker_offset+length]+=edge2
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
        with lock: x=np.concatenate(pcm)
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
        old_on,old_off=track_run(0); new_on,new_off=track_run(1)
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
        def locate(marker,lo,hi):
            lo=max(lo,0); hi=min(hi,len(x)-len(marker)+1)
            if lo>=hi: return None
            local=x[lo:hi+len(marker)-1]
            corr=np.correlate(local,marker,mode='valid')
            if a.first_ingress_hold_ms is not None:
                energy=np.r_[0.,np.cumsum(np.square(local,dtype=np.float64))]
                denominator=np.sqrt(np.maximum(0.,energy[len(marker):]-energy[:-len(marker)]))*np.linalg.norm(marker)
                valid=denominator>1.e-5
                scores=np.divide(corr,denominator,out=np.zeros_like(corr),where=valid)
                mx=int(np.argmax(scores))
            else:
                mx=int(np.argmax(corr))
            match=local[mx:mx+len(marker)]
            norm=np.linalg.norm(match)*np.linalg.norm(marker)
            quality=float(corr[mx]/norm) if norm else 0
            return lo+mx,round(quality,3)
        start_old=locate(edge0,(old_on-5)*n,(old_on+5)*n)
        source_end=start_old[0]+round(duration*fs)
        end_marker=locate(edge1,source_end-length-15*n,source_end-length+15*n)
        offset=marker_offset if a.first_ingress_hold_ms is not None else 0
        entrant_mark=locate(edge2,(new_on-8)*n+offset,(new_on+4)*n+offset)
        start_marker=(entrant_mark[0]-offset,entrant_mark[1])
        if a.first_ingress_hold_ms is not None:
            # The end marker measures the outgoing end, and its independently
            # known duration predicts the start. Recheck the beginning there,
            # rather than trusting a weak broadband match elsewhere.
            xp=end_marker[0]+length-round(duration*fs)
            calibrated=locate(edge0,xp-3,xp+4)
            assert (calibrated and calibrated[1]>=.35 and end_marker[1]>=.13 and
                    start_marker[1]>=.20 and abs(calibrated[0]-xp)<=1),(calibrated,end_marker,start_marker,xp)
            start_old=calibrated
            source_end=start_old[0]+round(duration*fs)
            assert len(ingress)==1 and '_run' in ingress[0]['thread'],ingress
            assert ingress[0]['gate_ms']>=a.first_ingress_hold_ms,ingress
        pcm_overlap=None
        if min(end_marker[1],start_marker[1])>=.07:
            pcm_overlap=round(1000*(end_marker[0]+length-start_marker[0])/fs)
        level=np.median(levels[old_on+20:old_on+50,0]); stable=np.flatnonzero(levels[old_on:old_off,0]>.95*level)
        ramp=round((source_end-(old_on+stable[-1])*n)*1000/fs) if len(stable) else None
        nominal_overlap=round(1000*(source_end-start_marker[0])/fs) if min(start_old[1],start_marker[1])>=.2 and not a.manual else None
        if a.short_fade_study:
            assert min(start_old[1],end_marker[1],start_marker[1])>=.07,(start_old,end_marker,start_marker)
            end=end_marker[0]+length;start=start_marker[0];pad=round(.018*fs)
            assert 0<min(start,end)-pad<max(start,end)+pad<len(x)
            window=x[min(start,end)-pad:max(start,end)+pad].astype(float)
            spans=np.flatnonzero(np.diff(np.r_[False,np.abs(window)<1e-7,False])).reshape(-1,2)
            flat=max((int(hi-lo) for lo,hi in spans),default=0)
            k=round(.005*fs)
            rms=np.sqrt(np.convolve(window**2,np.ones(k)/k,mode='valid'))
            ref=x[end-round(.25*fs):end-round(.15*fs)].astype(float)
            reference=float(np.sqrt(np.mean(ref**2))); assert reference>.025,reference
            jump=float(np.max(np.abs(np.diff(window))))
            carrier_min=None
            if a.short_fade_study in ('matched','opposed'):
                width=round(.018*fs)
                tone=2*np.pi*220*np.arange(width)/fs
                kernel=np.hanning(width)*np.exp(1j*tone)
                band=np.abs(np.convolve(window,kernel,mode='valid'))
                ref_band=np.abs(np.convolve(ref,kernel,mode='valid'))
                carrier_min=round(float(20*np.log10(max(float(band.min())/float(np.median(ref_band)),1.e-6))),2)
            ingress_gains={}
            if incoming_pcm:
                source=np.concatenate(incoming_pcm).astype(float)
                # Estimate the gain on the incoming deck, separately from final mixture.
                # Fit the known stereo-equal fixture to the source PCM by time window.
                for ms in (10,40,80,120,145,155,180):
                    at=round(fs*ms/1000); span=round(fs*.004)
                    if at+span<=len(source):
                        truth=x2[at:at+span]
                        ingress_gains[ms]=round(float(source[at:at+span]@truth/(truth@truth)),3)
            print('SHORT-WINDOWS',json.dumps(dict(fixture=a.short_fade_study,requested_ms=round(a.overlap*1000),
                configured_fade_in_ms=round(a.fade_in*1000),configured_fade_out_ms=round(a.out*1000),incoming_gains=ingress_gains,
                marker_overlap_ms=pcm_overlap,nominal_overlap_ms=nominal_overlap,flat_frames=flat,flat_ms=round(flat/fs*1000,3),
                minimum_5ms_db_rel=round(float(20*np.log10(max(float(rms.min())/reference,1.e-6))),2),
                largest_one_frame_step=round(jump,5),carrier_220hz_min_db_rel=carrier_min,reference_rms=round(reference,5),
                queue_drops=e.master_bus._physical_queue_drops.get('encoder:fixture',0),sample_rate=int(fs),
                outgoing_duration_s=a.duration,cold=a.cold,delay_s=a.delay,queued=a.queued,changed=a.change_queue,first_ingress=ingress,
                opens=[z for z in trace if z[0] in ('open','queue-change')],markers=[start_old,end_marker,start_marker])),flush=True)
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
        encoder_manager.encoders=[]
        try:
            e.shutdown()
        finally:
            logging.shutdown()
