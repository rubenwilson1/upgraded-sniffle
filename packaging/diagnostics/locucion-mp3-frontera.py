"""Disposable audio proof: the migrated bulletin starts after the whole hour voice."""
from voice_handoff_trace import VoiceHandoffTrace
import datetime as dt
from pcm_handoff_fit import handoff_fit, verified_disjoint_handoff
from pcm_reference_boundary import _locate, add_fixture_marker, capture_input_pcm, decoded_boundary, verified_decoded_cut
import os
from unittest.mock import patch
from pathlib import Path
import sys
import tempfile
import threading
import time

from_profile = tempfile.TemporaryDirectory(prefix='srb-informativo-pcm-',ignore_cleanup_errors=True)
os.environ.update(LOCALAPPDATA=from_profile.name, APPDATA=from_profile.name, SRB_MAIN_DATA_DIR=from_profile.name)
arguments = sys.argv[:]
sys.argv[:] = [sys.argv[0], '--profile', 'InformativoLab']
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import numpy as np
import soundfile as sf
from PySide6.QtWidgets import QApplication
import informativo
import accessibility_manager
with patch.object(accessibility_manager.AccessibilityManager, '_init_speech', lambda self: None):
    import main_app as m
sys.excepthook = sys.__excepthook__
# Collect reproducible synthetic PCM, leaving all original assertions intact.
def save_pcm_evidence(reason, pcm, fs):
    import base64,hashlib,zlib
    raw=np.asarray(pcm,dtype='<f4').tobytes()
    b64=base64.b64encode(zlib.compress(raw,9)).decode('ascii')
    print('AUDIT-PCM-METADATA',dict(reason=reason,rate=fs,length=len(raw)//4,sha256=hashlib.sha256(raw).hexdigest()),flush=True)
    for start in range(0,len(b64),24576):
        print(f'AUDIT-PCM-B64 {start//24576:04d} {b64[start:start+24576]}',flush=True)

def _save_failure(tp, obj, tb):
    if 'pcm' in globals(): save_pcm_evidence('original or independent diagnostic assertion failed',pcm,fs)
    sys.__excepthook__(tp,obj,tb)
sys.excepthook=_save_failure

for key in ('_startup_services', '_start_configured_remote_server', '_start_remote_services', '_check_updates'):
    setattr(m.RadioAutomationMainWindow, key, lambda *_, **__: None)
from stream_encoder import encoder_manager

hour_format = int(arguments[arguments.index('--hour-format')+1]) if '--hour-format' in arguments else 24
immediate = '--retardado' not in arguments
missing = '--missing-hour' in arguments
invalid_hour = '--bad-mp3' in arguments
mp3_hour = invalid_hour or '--valid-mp3' in arguments
expected_absent = missing or invalid_hour
exclude_hour = '--excluir-hora-anual' in arguments
exclude_news = '--excluir-informativo-anual' in arguments
with_promos = '--promos' in arguments
trace_clock = VoiceHandoffTrace(arguments[1:])
trace_clock.install(m)
app=QApplication([]); w=m.RadioAutomationMainWindow(); e=w.audio_engine
w._presenter_timer.stop(); w.clock_timer.stop(); w._tone_timer.stop()
m.accessibility.speak_player=lambda *a,**kw:None
stamp=[dt.datetime(2026,12,14,13,59,59)]
m.native_clock.now=lambda:stamp[0]
m.native_clock.offset_us=lambda:0
encoder_manager.stop_auto_connect()
chunks=[]; dispatched=[]; lk=threading.Lock()
class Sink:
    _op_lock=threading.RLock(); id='fixture'; is_connected=True; processed=True; volume=100; auto_connect=False; send_metadata=False
    def send_audio(self,block,*a,**kw):
        with lk:
            trace_clock.block(len(block))
            chunks.append(block[:,0].copy())
    def disconnect(self,*a,**kw): pass
encoder_manager.encoders=[Sink()]
encoder_manager.send_audio=lambda wet,**k:encoder_manager.encoders[0].send_audio(wet)
original_execute=w._execute_event_action
def trace(ev):
    dispatched.append(ev.get('_informativo_transfer'));return original_execute(ev)
w._execute_event_action=trace
fs=e.master_bus.sample_rate
with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
    root=Path(tmp); hour=root/(('h02m00' if hour_format==12 else 'h14m00')+('.mp3' if mp3_hour else '.wav')); bulletin=root/'bulletin.wav'; m3u=root/'bulletin.m3u'
    for p,f,length in ((hour,317,1.0),(bulletin,1031,.7)):
        if p==hour and expected_absent:continue
        t=np.arange(round(fs*length))/fs;y=.26*np.sin(2*np.pi*f*t)
        if (mp3_hour and not invalid_hour) or (expected_absent and p==bulletin):
            y = add_fixture_marker(y,fs,outgoing=p==hour)
        sf.write(p,np.column_stack((y,y)),fs)
    traces=capture_input_pcm(e,(hour,bulletin),fs) if mp3_hour and not invalid_hour else None
    if invalid_hour:
        old_duration=m.get_audio_duration_seconds
        def measure_rejection(path,*a,**kw):
            ret=old_duration(path,*a,**kw)
            if str(path)==str(hour):
                trace_clock.mark('probe.duration',ret)
                if '--calibrate-real-delay' in arguments:
                    time.sleep(.39)

            return ret
        m.get_audio_duration_seconds=measure_rejection
        hour.write_bytes(b'Not playable audio')
        original_open = sf.SoundFile
        def slow_bad_file(file, *args, **kwargs):
            if str(file)==str(hour) and threading.current_thread() is not threading.main_thread():
                time.sleep(1.10)
            return original_open(file,*args,**kwargs)
        sf.SoundFile=slow_bad_file
    m3u.write_text('bulletin.wav\n',encoding='utf-8')
    original=dict(name='Informativo aislado',action='Reproducir Archivo de Audio...',param=str(m3u),kind='Normal',
                 schedules=[dict(time='14:00:00',days=[0])],immediate=immediate)
    if '--directo' in arguments:
        e.scheduled_events=[]
        e.informativo_events=[dict(original, _informativo_transfer='fixture-directo')]
    else:
        e.scheduled_events,e.informativo_events=informativo.staged_transfer([original],[],0,original)
    if '--posiciones' in arguments:
        e.scheduled_events.extend(dict(name=f'Planificador {i}', kind='Normal', action='Reproducir Archivo de Audio...', param=str(root/f'{i}.wav'), schedules=[dict(time='14:00:00', days=[0], planner_position=i)], priority='Alta') for i in (1, 2))
    if with_promos:
        promo=root/'promo.wav'
        t=np.arange(round(fs*.45))/fs
        y=.26*np.sin(761*2*np.pi*t)
        sf.write(promo,np.column_stack((y,y)),fs)
        e.system_settings['promos']=dict(enabled=True,items=[dict(name='Promo aislada',path=str(promo))],
            schedules=[dict(name='Prueba conjunta',days='1',time='14:00:00',quantity=1,immediate=True)])
    e.informativo_exclusions={};e.time_announcement_enabled=True;e.time_announcement_format=hour_format
    e.time_announcement_folder=str(root);e.manual_time_folder='';e.automatic_time_minutes=[0];e.automatic_time_exclusions=[]
    e.toks_settings['enabled']=False;e.fade_settings['enabled']=False;e.time_fades['enabled']=False
    if exclude_hour:
        e.automatic_time_exclusions=[dict(annual_dates=['12-14'],days=[],schedules=[])]
    if exclude_news:
        from programme_exclusions import make_config
        e.informativo_exclusions=make_config({},[dict(annual_dates=['12-14'],hours=None)])
    if '--calibrate-preroll' in arguments:
        until=time.monotonic()+.55
        while time.monotonic()<until: trace_clock.poll_ui(app);time.sleep(.005)
    w._on_clock_tick();stamp[0]=dt.datetime(2026,12,14,14)
    with lk: origin_frames=sum(map(len,chunks))
    trigger=trace_clock.now(); w._on_clock_tick()
    if not (expected_absent or exclude_hour or exclude_news):
        assert w._protected_hourly_in_progress()
        assert len(w._pending_scheduled_events)==(3 if '--posiciones' in arguments else 1)+int(with_promos) and not dispatched
        assert w._pending_scheduled_events[0]['_after_hourly_voice']
        assert w._pending_scheduled_events[0]['_informativo_due'] and '_planner_position_rank' not in w._pending_scheduled_events[0]
        assert [ev['_planner_position_rank'][1] for ev in list(w._pending_scheduled_events)[1:] if not ev.get('_promo_quantity')] == ([0, 1] if '--posiciones' in arguments else [])
    end=time.monotonic()+(6 if invalid_hour else 3.0 if with_promos else 2.25)
    while time.monotonic()<end:trace_clock.poll_ui(app);time.sleep(.005)
    with lk: pcm=np.concatenate(chunks)
    n=round(fs*.01);t=np.arange(n)/fs
    windows=pcm[:len(pcm)//n*n].reshape(-1,n)
    diag_basis=np.array([fn(2*np.pi*f*t) for f in (317,1031) for fn in (np.sin,np.cos)]).T
    diag_level=np.linalg.norm((windows@np.linalg.pinv(diag_basis).T).reshape(-1,2,2),axis=2)
    diag_voice=np.flatnonzero(diag_level[:,0]>.044)
    diag_next=np.flatnonzero(diag_level[:,1]>.044)
    first_pcm_sample=int(diag_next[0])*n if len(diag_next) else None
    if expected_absent and not exclude_news and first_pcm_sample is not None:
        pure, reference_rate=sf.read(bulletin,always_2d=True,dtype='float32')
        assert reference_rate==fs
        marker_offset,width=round(.035*fs),round(.075*fs)
        marker_at,confidence=_locate(pcm,pure[marker_offset:marker_offset+width,0],first_pcm_sample+marker_offset,fs)
        first_pcm_sample=marker_at-marker_offset
        assert first_pcm_sample>=origin_frames, (first_pcm_sample,origin_frames)
        print('AUDIBLE-NEWS-WITNESS',first_pcm_sample,confidence,flush=True)
    audited=trace_clock.dump(fs,int(diag_voice[-1]+1)*n if len(diag_voice) else None,first_pcm_sample)
    # Fit the frequencies jointly to remove spectral leakage from finite windows.
    basis=np.array([fn(2*np.pi*f*t) for f in (317,1031,761) for fn in (np.sin,np.cos)]).T
    coefficients=windows@np.linalg.pinv(basis).T
    bands=np.linalg.norm(coefficients.reshape(-1,3,2),axis=2)
    voice,news,promos=[np.flatnonzero(bands[:,i]>.075) for i in range(3)]
    if exclude_news:
        assert len(voice)>=92 and not len(news) and not any(dispatched), (voice,news,dispatched)
        print('PASS exclusión anual del informativo deja íntegra la locución horaria',flush=True)
        encoder_manager.encoders=[];e.shutdown()
        sys.exit(0)
    if with_promos:
        assert len(promos)>=38 and verified_disjoint_handoff(pcm, fs, (1031,761), news, promos, n), (promos, news)
        print('PASS Promo después de locución e informativo; promo_ms', [int(10*promos[0]),int(10*(promos[-1]+1))],flush=True)
    if expected_absent:
        first=audited['edge_monotonic_ms'][1]
        rejected=next((row[0] for row in trace_clock.events if row[1]=='probe.duration' and not row[2]),None)
        print('AUDIO-MP3-REJECTION',dict(sound_from_trigger_wall_ms=round(first-trigger,2) if first is not None else None,
                first_from_rejection_wall_ms=round(first-rejected,2) if first is not None and rejected is not None else None,
                capture_origin_ms=round(origin_frames*1000/fs,2),absolute_capture_first_ms=int(news[0])*10 if len(news) else None,
                bulletin_duration_ms=int(len(news))*10, times_released=dispatched.count(e.informativo_events[0]['_informativo_transfer']),
                trigger=trigger,rejected=rejected, first_audible_mark_ms=first),flush=True)
        print('Missing/invalid hour latency:', int(news[0])*10 if len(news) else None, 'ms, dispatches:',len(dispatched),flush=True)
    assert len(news)>=62 and dispatched.count(e.informativo_events[0]['_informativo_transfer'])==1
    assert w.list_tracks.count()==0
    if expected_absent or exclude_hour:
        assert not len(voice)
        if exclude_hour:
            print('PASS exclusión anual de la locución deja salir el informativo',flush=True)
    else:
        if not mp3_hour and len(voice) and len(news) and news[0] <= voice[-1]:
            print('HANDOFF voice/news', handoff_fit(pcm, fs, (317,1031), voice, news, n), flush=True)
        assert len(voice)>=92 and news[0]-voice[-1]<=15,(voice,news)
        if mp3_hour and not invalid_hour:
            decoded_hour,sr_hour=sf.read(hour,always_2d=True,dtype='float32')
            decoded_news,sr_news=sf.read(bulletin,always_2d=True,dtype='float32')
            assert sr_hour==fs==sr_news
            decoded_hour,decoded_news=decoded_hour[:,0],decoded_news[:,0]
            for overlap_ms in (0,3,9,22):
                lead=round(fs*.30)
                overlap=round(overlap_ms*fs/1000)
                old_end=lead+len(decoded_hour)
                new_start=old_end-overlap
                positive=np.zeros(new_start+len(decoded_news)+lead,dtype=np.float32)
                positive[lead:old_end]+=decoded_hour
                positive[new_start:new_start+len(decoded_news)]+=decoded_news
                control=decoded_boundary(positive,fs,decoded_hour,decoded_news,old_end,new_start)
                assert control['gap_samples']==-overlap,(overlap_ms,control)
                if overlap:
                    assert control['shared']['simultaneous_rms']<.00008,(overlap_ms,control)
                    assert control['shared']['best_cut_rms']>.008,(overlap_ms,control)
            print('PASS control positivo MP3: distingue 3, 9 y 22 ms de solape del corte exacto',flush=True)
            actual_voice,actual_news=[np.concatenate(traces[str(path)]) for path in (hour,bulletin)]
            print('PCM decoder y entregado:', [(len(reference),len(actual)) for reference,actual in
                  ((decoded_hour,actual_voice),(decoded_news,actual_news))],flush=True)
            assert len(actual_voice)>=round(fs*.95) and len(actual_news)>=round(fs*.64)
            result=verified_decoded_cut(pcm,fs,actual_voice,actual_news,int(voice[-1]+1)*n,int(news[0])*n)
            assert result['gap_samples']>=0 and 'shared' not in result,result
            print('PASS MP3 válido: frontera medida sobre el PCM real entregado al mezclador',result,flush=True)
        else:
            assert verified_disjoint_handoff(pcm, fs, (317,1031), voice, news, n), (voice,news)
        shared = np.flatnonzero((bands[:,0]>.06)&(bands[:,1]>.06))
        if len(shared) and not mp3_hour:
            # A lower-threshold coincident bin still needs the same sample proof.
            assert len(shared)==1
            voice_low,news_low=[np.flatnonzero(bands[:,i]>.06) for i in (0,1)]
            assert verified_disjoint_handoff(pcm, fs, (317,1031), voice_low, news_low, n)
        assert np.max(bands[:max(0,voice[-1]-1),1])<.025,(voice,news,bands[:voice[-1]+1,1].max())
    if expected_absent:
        assert first is not None, 'No actual bulletin PCM'
        if invalid_hour:
            assert rejected is not None and rejected>=trigger, ('missing timed rejection',rejected,trigger)
            assert 0 <= first-rejected <= 300, ('real rejection-to-bulletin latency outside 300 ms',first-rejected)
        assert 0 <= first-trigger <= 300, ('real scheduled-to-bulletin latency outside 300 ms',first-trigger)
        print('PASS reject and scheduled first-audio timing stays within 300 ms',flush=True)
    print('PASS transferred hidden M3U:',hour_format, 'Inmediato' if immediate else 'Retardado',
          'hour absent' if expected_absent or exclude_hour else 'hour ends before bulletin',
          'hour_ms',None if expected_absent or exclude_hour else [int(10*voice[0]),int(10*(voice[-1]+1))],'bulletin_ms',[int(10*news[0]),int(10*(news[-1]+1))],flush=True)
encoder_manager.encoders=[];e.shutdown()
