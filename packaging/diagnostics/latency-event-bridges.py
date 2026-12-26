"""A/B with real Planificador and programme PCM; no production profile/device."""
from voice_handoff_trace import VoiceHandoffTrace
import datetime as dt
import json
import hashlib
import logging
import os
import shutil
from pathlib import Path
import sys
import tempfile
import threading
import time
from unittest.mock import patch

import numpy as np
import soundfile as sf
from PySide6.QtWidgets import QApplication

mode = sys.argv[1]
assert mode in ('playlist','folder','hora','hora-sola','global-capture','hora-captura','hora-captura-sola')
hourly = mode.startswith('hora')
hour_capture = mode.startswith('hora-captura')
capture_overlap = float(os.environ.get('SRB_FIXTURE_CAPTURE_OVERLAP', '5'))
with_event = not mode.endswith('-sola')
long_m3u = os.environ.get('SRB_FIXTURE_M3U_30MIN') == '1'
slow = int(sys.argv[2])/1000
with tempfile.TemporaryDirectory(prefix='srb-latency-bridge-',ignore_cleanup_errors=True) as tmp:
    root=Path(tmp)
    os.environ.update(LOCALAPPDATA=tmp,APPDATA=tmp,SRB_MAIN_DATA_DIR=tmp)
    sys.argv[:]=[sys.argv[0],'--profile','BridgeLab']
    sys.path.insert(0,os.environ.get('SRB_TRIAL_ROOT',str(Path(__file__).resolve().parents[2])))
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager,'_init_speech',lambda self:None):
        import main_app as m
    sys.excepthook=sys.__excepthook__
    import player
    import native_mixer
    from stream_encoder import encoder_manager
    for method in ('_startup_services','_start_configured_remote_server','_start_remote_services','_check_updates'):
        setattr(m.RadioAutomationMainWindow,method,lambda *_,**__:None)
    if sys.platform!='win32':
        m.NativeBusQueue.open=classmethod(lambda cls,frames,cap:cls(native_mixer._lib,frames,cap))
    m.accessibility.speak_player=lambda *_,**__:None
    trace_clock = VoiceHandoffTrace([mode, "long-m3u" if long_m3u else "standard"])
    if hourly: trace_clock.install(m)
    app=QApplication([])
    w=m.RadioAutomationMainWindow()
    e=w.audio_engine
    for key in ('_presenter_timer','_tone_timer'):
        getattr(w,key).stop()
    encoder_manager.stop_auto_connect()
    fs=e.master_bus.sample_rate
    gate_arms=[]
    arm=e.master_bus.arm_local_ingress
    def arm_ingress(*args,**kwargs):
        armed=arm(*args,**kwargs)
        gate_arms.append(armed)
        return armed
    e.master_bus.arm_local_ingress=arm_ingress
    oldname='h02m00.mp3' if hour_capture else 'h02m00.wav' if hourly else 'music-start.wav'
    media_ext = os.getenv('SRB_HOUR_NEXT_EXT') or ('.mp3' if os.environ.get('SRB_FIXTURE_NEXT_MP3') == '1' else '.wav')
    eventname, aftername = 'event'+media_ext, 'music-next'+media_ext
    first,event,after=[str(root/name) for name in (oldname,eventname,aftername)]
    voice_root = root
    if hourly and os.environ.get('SRB_FIXTURE_LONG_RETURN') == '1':
        voice_root = root/'hour'
        voice_root.mkdir()
        first = str(voice_root/oldname)
    frequencies=(317,1031,587)
    durations=(12.,10.,10.) if mode=='global-capture' or hour_capture else (2.9,1.45,2.6)
    if long_m3u:
        durations=(durations[0],300.,durations[2])
    if os.environ.get('SRB_FIXTURE_LONG_RETURN') == '1':
        durations = (*durations[:2],28.)
    for path,f,duration in zip((first,event,after),frequencies,durations):
        t=np.arange(min(fs,round(duration*fs)))/fs
        tone=.30*np.sin(2*np.pi*f*t)
        stereo=np.column_stack((tone,tone))
        with sf.SoundFile(path, mode='w', samplerate=fs, channels=2) as target:
            remaining=round(duration*fs)
            while remaining:
                count=min(remaining,len(stereo))
                target.write(stereo[:count])
                remaining-=count
    start=time.monotonic()
    entry=after
    rotation=None
    if hourly and os.getenv('SRB_HOUR_NEXT_RANDOM'):
        collection=root/'music'; collection.mkdir()
        dest=collection/Path(after).name
        os.replace(after,dest); after=str(dest)
        entry=m.RANDOM_PREFIX+str(collection)
    if hourly and os.getenv('SRB_HOUR_NEXT_ROT'):
        rotation=root/'continued.rot'
        rotation.write_text(after+'\n'+event+'\n',encoding='utf8')
        entry=str(rotation)
    planner_fade = os.environ.get('SRB_FIXTURE_PLANNER_FADE')
    separate_music = not hourly and planner_fade is not None and os.environ.get('SRB_FIXTURE_EVENT_IMMEDIATE') == '1'
    if separate_music:
        outgoing_folder=root/'outgoing'; outgoing_folder.mkdir()
        destination=outgoing_folder/Path(first).name
        os.replace(first,destination); first=str(destination)
    entries=[entry] if hourly else [first,after]
    start_at=dt.datetime(2026,12,14,13,59,57)
    m.native_clock.now=lambda:start_at+dt.timedelta(seconds=time.monotonic()-start)
    m.native_clock.offset_us=lambda:0
    e.system_settings['publicidad_enabled']=False
    e.toks_settings['enabled']=False
    e.time_announcement_enabled=hourly
    e.time_announcement_folder=str(voice_root) if hourly else ''
    e.time_announcement_format=12
    e.automatic_time_minutes=[0]
    e.automatic_time_exclusions=[]
    e.fade_settings.update(enabled=True,curve='linear',**{'in':0.,'out':.5,'overlap':.1},trim_silence=False)
    e.time_fades.update(enabled=True,curve='linear',**{'in':0.,'out':.5,'overlap':.1})
    if mode == 'global-capture' or hour_capture:
        e.fade_settings.update(curve='fast', **{'in':0., 'out':capture_overlap, 'overlap':capture_overlap}, trim_silence=True, silence_db=-35, fade_on_stop=True)
    if planner_fade is not None:
        e.immediate_music_handoff_seconds = 5.  # the outgoing file policy must win
    if hour_capture:
        e.time_fades.update(**{'in':0.,'out':0.,'overlap':capture_overlap})
    if hourly and os.environ.get('SRB_FIXTURE_HOUR_BLEND') is not None:
        e.time_fades['overlap'] = float(os.environ['SRB_FIXTURE_HOUR_BLEND'])
        e.time_fades['out'] = e.time_fades['overlap']
    if mode == 'global-capture' and os.environ.get('SRB_FIXTURE_MUSIC_EVENT') == '1':
        e.folder_fades=[dict(folder=str(root), type='Música')]
    if mode == 'folder':
        e.fade_settings.update(enabled=False, overlap=0.)
        e.folder_fades = [dict(folder=str(root), type='Música', enabled=True, **{'in':0., 'out':.25, 'overlap':.25})]
        assert e.fades_for(first)['enabled'], e.folder_fades
    if separate_music:
        overlap=float(planner_fade)
        e.folder_fades.insert(0,dict(folder=str(outgoing_folder),type='Música', enabled=True,
                                  out=overlap,overlap=overlap,**{'in':0.}))
    input_cue = os.environ.get('SRB_FIXTURE_EVENT_INPUT_CUE')
    return_cue = os.environ.get('SRB_FIXTURE_EVENT_RETURN_CUE')
    if (input_cue or return_cue) and mode == 'folder':
        e.folder_fades[0].update(out=.10, overlap=.10)
    if input_cue or return_cue:
        from fade_handoff import CUE_FILE_NAME, cue_for_path, load_verified_cues
        # The bridge test verifies the 0.20 s fallback on a protected entry.
        # The separate playlist assay checks 0.35 s where it fits.
        marks = [{'path': str(path), 'sha256': hashlib.sha256(Path(path).read_bytes()).hexdigest(),
                  'point_seconds': float(point), 'protected_until_seconds': max(0., float(point) - .25)}
                 for path, point in ((first, input_cue), (event, return_cue)) if point]
        manifest = root / CUE_FILE_NAME
        manifest.write_text(json.dumps({'version': 1, 'media': marks}), encoding='utf-8')
        e.verified_music_cues = load_verified_cues(manifest)
        for mark in marks:
            path = mark['path']
            cue = cue_for_path(e.verified_music_cues, path)
            assert cue and cue.matches(path), 'The exact bridge fixture did not load its marker'
    exact='14:00:00'  if hourly else '13:59:58'
    immediate = os.environ.get('SRB_FIXTURE_EVENT_IMMEDIATE') == '1'
    e.scheduled_events=[dict(name='Evento de prueba',param=event,action='Reproducir Archivo de Audio...',kind='Normal',immediate=immediate,schedules=[dict(time=exact,days=[0])])] if with_event else []
    m3u = with_event and os.environ.get('SRB_FIXTURE_EVENT_M3U') == '1'
    if hourly and with_event and os.environ.get('SRB_FIXTURE_BULLETIN') == '1':
        assert not m3u
        bulletin=e.scheduled_events.pop()
        bulletin['name']='Boletín de prueba'
        bulletin['schedules'][0]['time']='14:00:00' if os.getenv('SRB_HOUR_BULLETIN_SAME') else '14:00:01'
        e.informativo_events=[bulletin]
    list_opens=[]
    if m3u:
        outer = root/'scheduled.m3u'
        nested = root/'inner.m3u'
        outer.write_text('#EXTM3U\ninner.m3u\n',encoding='utf-8')
        nested.write_text('#EXTM3U\n'+Path(event).name+'\n',encoding='utf-8')
        e.scheduled_events[0]['param'] = str(outer)
        if long_m3u:
            m3u_files=[event]+[str(root/('music-'+str(i)+media_ext)) for i in range(2,7)]
            for song in m3u_files[1:]:
                shutil.copyfile(event,song)
            nested.write_text('#EXTM3U\n'+'\n'.join(Path(p).name for p in m3u_files)+'\n',encoding='utf-8')
        else:
            m3u_files=[event,after]
        if os.environ.get('SRB_FIXTURE_M3U_PRINCIPAL') == '1':
            if not long_m3u:
                nested.write_text('#EXTM3U\n'+Path(event).name+'\n'+Path(after).name+'\n',encoding='utf-8')
            e.scheduled_events[0]['m3u_principal'] = True
        expand = w._expand_m3u_files_core
        def expanding(files, *args, **kwargs):
            if list(files)==[str(outer)]:
                list_opens.append((threading.current_thread().name, round((time.monotonic()-start)*1000,2)))
                time.sleep(.12)
            return expand(files,*args,**kwargs)
        w._expand_m3u_files_core = expanding
    if with_event and os.environ.get('SRB_FIXTURE_EVENT_BLOCK') == '1':
        e.scheduled_events[0].update(block=True, block_minutes=0)
    w._playlist_replace(entries,None,w.deck_principal_list,announce=False)
    w.list_tracks.setCurrentRow(0)
    opens=[]; plays=[]; used_prepared=[]; track_eof={}; capture=[]
    lock=threading.Lock()
    old_open=player.sf.SoundFile
    def open_media(path,*args,**kwargs):
        if str(path) in (event,after) and threading.current_thread() is not threading.main_thread():
            opens.append((Path(path).name,threading.current_thread().name,round((time.monotonic()-start)*1000,2)))
            if slow:
                time.sleep(slow)
        return old_open(path,*args,**kwargs)
    original_play=player.AudioPlayerDeck.play_track
    def play(deck,path,*args,**kwargs):
        plays.append((Path(path).name,round((time.monotonic()-start)*1000,2),[kwargs.get(k) for k in ('fade_in','fade_out','overlap')]))
        get_pcm = kwargs.get('prepared_audio')
        if get_pcm is not None:
            def trace_prepared(candidate):
                payload = get_pcm(candidate)
                if payload is not None:
                    used_prepared.append(Path(candidate).name)
                return payload
            kwargs['prepared_audio'] = trace_prepared
        return original_play(deck,path,*args,**kwargs)
    cold = os.environ.get('SRB_FIXTURE_EVENT_COLD') == '1'
    if cold:
        import scheduled_audio_prep
        w._prepare_upcoming_event_audio = lambda *_: None
        source_open = scheduled_audio_prep._open_reader
        def slow_scheduled_open(path):
            if str(path) == event and sys.platform == 'win32':
                # Windows opens an existing shared handle, not a path passed to
                # SoundFile, so the ordinary injection would miss that worker.
                opens.append((Path(path).name,threading.current_thread().name,round((time.monotonic()-start)*1000,2)))
                time.sleep(slow)
            return source_open(path)
        scheduled_audio_prep._open_reader = slow_scheduled_open
    player.sf.SoundFile=open_media
    player.AudioPlayerDeck.play_track=play
    class Sink:
        _op_lock=threading.RLock(); id='fixture'; is_connected=True; processed=True
        volume=100; auto_connect=False; send_metadata=False
        def send_audio(self,pcm,*_,**__):
            with lock:
                trace_clock.block(len(pcm))
                capture.append(pcm[:,0].copy())
        def disconnect(self,*_,**__):
            pass
    sink=Sink()
    encoder_manager.encoders=[sink]
    encoder_manager.send_audio=lambda wet,**kw:sink.send_audio(wet)
    if not hourly:
        w._play_deck(1)
    end=start+(30 if hour_capture else 28 if mode=='global-capture' else 8.7 if hourly else 6.2)+4*slow
    try:
        while time.monotonic()<end:
            trace_clock.poll_ui(app);time.sleep(.003)
            tail_capture = 5.5 if mode == 'global-capture' and os.environ.get('SRB_FIXTURE_MUSIC_EVENT') == '1' else .85
            first_verified = 1 if long_m3u else 1+with_event
            if len(plays)>first_verified and time.monotonic()-start>plays[first_verified][1]/1000+tail_capture:
                break
        with lock:
            pcm=np.concatenate(capture)
        capture_wav = os.environ.get('SRB_FIXTURE_CAPTURE_WAV')
        if capture_wav:
            sf.write(capture_wav, pcm[:round(fs*3.0)], fs)
        steps=round(fs*.01)
        t=np.arange(steps)/fs
        basis=np.array([fn(2*np.pi*f*t) for f in frequencies for fn in (np.sin,np.cos)]).T
        fit=pcm[:len(pcm)//steps*steps].reshape(-1,steps)@np.linalg.pinv(basis).T
        levels=np.linalg.norm(fit.reshape(-1,3,2),axis=2)
        runs={}
        indexes=(0,1) if long_m3u else (0,1,2) if with_event else (0,2)
        for i in indexes:
            b=np.flatnonzero(np.diff(np.r_[False,levels[:,i]>.035,False])).reshape(-1,2)
            runs[i]=next((int(a),int(z)) for a,z in b if z-a>=8)
        expected=[oldname,eventname] if long_m3u else [oldname,eventname,aftername] if with_event else [oldname,aftername]
        assert [row[0] for row in plays[:len(expected)]]==expected,plays
        if m3u and os.environ.get('SRB_FIXTURE_M3U_PRINCIPAL') == '1':
            assert w._get_playlist_items()==m3u_files and w._playlist_file==str(outer)
        else:
            assert w._get_playlist_items()==entries
        spans=[runs[i] for i in indexes]
        assert all(a[0]<b[0] for a,b in zip(spans,spans[1:]))
        handoff_trace = trace_clock.dump(fs, spans[0][1]*steps, spans[1][0]*steps) if hourly else None
        gaps=[(b[0]-a[1])*10 for a,b in zip(spans,spans[1:])]
        nominal=[(b[0]-a[0])*10-round(d*1000) for a,b,d in zip(spans,spans[1:],durations)]
        if return_lead := os.getenv('SRB_FIXTURE_EVENT_EXPECT_RETURN_LEAD'):
            expected_return = round(float(return_lead)*1000)
            assert abs(nominal[1]+expected_return)<=20, (expected_return,nominal,plays)
        expected_lead = os.getenv('SRB_HOUR_EXPECT_LEAD')
        if expected_lead is not None:
            expected_ms=round(float(expected_lead)*1000)
            assert abs(nominal[0]+expected_ms)<=20,(expected_ms,nominal,plays)
            assert any(gate_arms),(gate_arms,handoff_trace)
            assert gaps[0]<=10 if not expected_ms else gaps[0]<0,(gaps,plays)
            if rotation:
                assert e.rot_manager.get_position(str(rotation))==2, (e.rot_manager.rot_indices,plays)
        if os.environ.get('SRB_FIXTURE_CHECK') == '1':
            if mode == 'global-capture' and os.environ.get('SRB_FIXTURE_MUSIC_EVENT') == '1':
                locked = os.environ.get('SRB_FIXTURE_EVENT_BLOCK') == '1'
                assert abs(nominal[1] + (0 if locked else 5000)) < 90, (nominal, plays)
                assert gaps[1] > 1300 if locked else gaps[1] < -2800, (gaps, plays)
            if hourly:
                if hour_capture:
                    assert plays[0][2] == [0.,0.,capture_overlap], plays
                assert abs(nominal[0]) <= 40, (nominal, plays)
                assert levels[spans[0][0]+round(durations[0]*100)-20,0]/levels[spans[0][0]+80,0] > .90
        precise = None
        if os.environ.get('SRB_FIXTURE_FINE_OVERLAP') == '1':
            fine = round(fs*.002)
            tiny = np.arange(fine)/fs
            fit_basis = np.array([fn(2*np.pi*f*tiny) for f in frequencies for fn in (np.sin,np.cos)]).T
            coeff = pcm[:len(pcm)//fine*fine].reshape(-1,fine)@np.linalg.pinv(fit_basis).T
            band = np.linalg.norm(coeff.reshape(-1,3,2),axis=2)
            step_ms = fine/fs*1000
            # Restrict the measurement to the first event ingress. There is
            # also a different event->song handoff later in this fixture.
            entrant = indexes[1]
            cut = round((runs[entrant][0]*10)/step_ms)
            earlier = max(0,cut-10)
            later = min(len(band),cut+round(1250/step_ms))
            band = band[earlier:later,[0,entrant]]
            precise = {str(level): round(step_ms * np.count_nonzero(np.all(band>level,axis=1)),2)
                       for level in (.003,.01,.08)}
        print(json.dumps(dict(mode=mode, handoff_trace=handoff_trace, fine_overlap_ms=precise, list_music_seconds=1800 if long_m3u and m3u else None,
            first_event_sha256=hashlib.sha256(Path(event).read_bytes()).hexdigest() if long_m3u else None,simulated_slow_open_ms=round(slow*1000),
            pcm_gate_arms=gate_arms, audible_gaps_ms=gaps, nominal_gaps_ms=nominal,
            voice_tail_rms_ratio=(round(levels[spans[0][0]+round(durations[0]*100)-20,0]/levels[spans[0][0]+80,0],3)
                                  if hourly else None),
            starts_ms=[a*10 for a,_ in spans],list_reads=list_opens,opens=opens,prepared_pcm_used=used_prepared,plays=plays),ensure_ascii=False),flush=True)
    finally:
        encoder_manager.encoders=[]
        e.shutdown()
        logging.shutdown()
