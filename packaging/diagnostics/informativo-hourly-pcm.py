"""Disposable audio proof: the migrated bulletin starts after the whole hour voice."""
from voice_handoff_trace import VoiceHandoffTrace
import builtins
import datetime as dt
import io
from pcm_handoff_fit import handoff_fit, verified_disjoint_handoff
from pcm_reference_boundary import add_fixture_marker, capture_input_pcm, decoded_boundary, verified_decoded_cut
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
for key in ('_startup_services', '_start_configured_remote_server', '_start_remote_services', '_check_updates'):
    setattr(m.RadioAutomationMainWindow, key, lambda *_, **__: None)
from stream_encoder import encoder_manager
if sys.platform!='win32':
    from native_mixer import _lib
    if _lib is not None:
        m.NativeBusQueue.open=classmethod(lambda cls,frames,cap:cls(_lib,frames,cap))

hour_format = int(arguments[arguments.index('--hour-format')+1]) if '--hour-format' in arguments else 24
immediate = '--retardado' not in arguments
missing = '--missing-hour' in arguments
exclude_hour = '--excluir-hora-anual' in arguments
exclude_news = '--excluir-informativo-anual' in arguments
with_promos = '--promos' in arguments
cold_news = '--boletin-frio' in arguments
with_toks = '--tocks' in arguments
renewed_news = '--boletin-renovado' in arguments
long_renewed_news = '--boletin-renovado-largo' in arguments
renewed_news = renewed_news or long_renewed_news
news_freq = 1379 if renewed_news else 2123 if with_toks else 1031
trace_clock = VoiceHandoffTrace(arguments[1:])
trace_clock.install(m)
app=QApplication([]); w=m.RadioAutomationMainWindow(); e=w.audio_engine
w._presenter_timer.stop(); w.clock_timer.stop(); w._tone_timer.stop()
if os.getenv('SRB_TRACE_COLD_GATE') == '1':
    bus=e.master_bus
    original_arm=bus.arm_local_ingress
    original_submit=bus.submit_audio
    original_release=w._hourly_pcm_release
    release_participants=set()
    first_at={}
    notes=[]
    def state(source):
        q=bus._sources.get(source)
        if q is None: return None
        return {'frames':q.frames,'write':q.write_cursor() if hasattr(q,'write_cursor') else None}
    def arm_gate(outgoing,incoming,offset):
        before=[state(outgoing),state(incoming)]
        result=original_arm(outgoing,incoming,offset)
        print('COLD-ARM',trace_clock.now(),outgoing,incoming,round(offset*bus.sample_rate),before,result,flush=True)
        return result
    def mark_submit(source,block,*args,**kw):
        if source in release_participants and source not in first_at and block is not None and len(block):
            first_at[source]=trace_clock.now()
            print('COLD-FIRST-SUBMIT',first_at[source],source,len(block),state(source),flush=True)
        return original_submit(source,block,*args,**kw)
    def mark_release(voice,token,spare,overlap):
        release_participants.add(spare.source_id)
        print('COLD-RELEASE-PREP',trace_clock.now(),voice.source_id,spare.source_id,token,overlap,flush=True)
        release=original_release(voice,token,spare,overlap)
        if release is None:return None
        def wait():
            start=trace_clock.now()
            result=release()
            print('COLD-RELEASE-RETURN',start,trace_clock.now(),result,flush=True)
            return result
        return wait
    bus.arm_local_ingress=arm_gate
    bus.submit_audio=mark_submit
    w._hourly_pcm_release=mark_release

m.accessibility.speak_player=lambda *a,**kw:None
stamp=[dt.datetime(2026,12,14,13,59,59)]
m.native_clock.now=lambda:stamp[0]
m.native_clock.offset_us=lambda:0
encoder_manager.stop_auto_connect()
chunks=[]; full_chunks=[]; dispatched=[]; lk=threading.Lock()
fixture_full_enabled = with_toks and cold_news
sample_offset=0

def write_fixture_capture(tag,reason,signal):
    import base64
    import hashlib
    import zlib
    raw=np.asarray(signal,dtype='<f4').tobytes()
    packed=base64.b64encode(zlib.compress(raw,9)).decode('ascii')
    print('FULL-PCM-EVIDENCE-METADATA',dict(tag=tag,reason=reason,rate=fs,dtype='<f4',samples=len(raw)//4,
          original_crop_sample=sample_offset,sha256=hashlib.sha256(raw).hexdigest(),
          encoding='base64/zlib little-endian float32 mono generated fixture'),flush=True)
    for i in range(0,len(packed),24576):
        print(f'FULL-PCM-EVIDENCE-B64 {tag} {i//24576:04d} {packed[i:i+24576]}',flush=True)

def save_failed_fixture(exc_type, exc, tb):
    if fixture_full_enabled and full_chunks:
        with lk: failed_pcm=np.concatenate(full_chunks)
        write_fixture_capture('mix','original check failed',failed_pcm)
    sys.__excepthook__(exc_type,exc,tb)
sys.excepthook=save_failed_fixture
class Sink:
    _op_lock=threading.RLock(); id='fixture'; is_connected=True; processed=True; volume=100; auto_connect=False; send_metadata=False
    def send_audio(self,block,*a,**kw):
        with lk:
            trace_clock.block(len(block))
            copied=block[:,0].copy()
            chunks.append(copied)
            if fixture_full_enabled: full_chunks.append(copied)
    def disconnect(self,*a,**kw): pass
encoder_manager.encoders=[Sink()]
encoder_manager.send_audio=lambda wet,**k:encoder_manager.encoders[0].send_audio(wet)
original_execute=w._execute_event_action
def trace(ev):
    dispatched.append(ev.get('_informativo_transfer'));return original_execute(ev)
w._execute_event_action=trace
fs=e.master_bus.sample_rate
with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
    root=Path(tmp); hour=root/('h02m00.wav' if hour_format==12 else 'h14m00.wav'); bulletin=root/('bulletin.mp3' if renewed_news else 'bulletin.wav'); m3u=root/'bulletin.m3u'
    for p,f,length in ((hour,317,1.0),(bulletin,1031 if renewed_news else news_freq,70. if long_renewed_news else .7)):
        if p==hour and missing:continue
        t=np.arange(round(fs*length))/fs;y=.26*np.sin(2*np.pi*f*t)
        if with_toks or (renewed_news and p==hour):
            y=add_fixture_marker(y,fs,outgoing=p==hour)
        sf.write(p,np.column_stack((y,y)),fs)
    traces=capture_input_pcm(e,(hour,bulletin),fs) if renewed_news or with_toks else None
    pip_submitted=[]; pip_clear=[]; src_ids={}
    if fixture_full_enabled:
        original_sample_submit=e.master_bus.submit_audio
        original_source_clear=e.master_bus.clear_source
        pip_decks={d.source_id:d for d in e.principal_decks}
        def trace_pip_submit(source_id,pcm,source_rate=44100,**kw):
            deck=pip_decks.get(source_id)
            if deck is not None and str(deck.current_track).startswith('[SRB-PIPS:') and source_rate==fs:
                src_ids[source_id]=deck._play_token
                pip_submitted.append(pcm[:,0].copy())
            return original_sample_submit(source_id,pcm,source_rate,**kw)
        def trace_pip_clear(source_id):
            if source_id in src_ids:
                pip_clear.append((trace_clock.now(),source_id,e.master_bus.source_buffer_frames(source_id)))
            return original_source_clear(source_id)
        e.master_bus.submit_audio=trace_pip_submit
        e.master_bus.clear_source=trace_pip_clear

    m3u.write_text(bulletin.name+'\n',encoding='utf-8')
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
    e.toks_settings['enabled']=with_toks;e.fade_settings['enabled']=False;e.time_fades['enabled']=False
    if fixture_full_enabled:
        # Start the independent, continuous PCM capture before the first pip.
        # The old slice below still clears at exactly the old point, so the
        # original overlap and spectral threshold checks use the same window.
        before_end=time.monotonic()+.15
        while time.monotonic()<before_end:
            trace_clock.poll_ui(app); time.sleep(.005)
        with lk: assert sum(map(len,full_chunks))>=round(.07*fs)
    if with_toks:
        stamp[0]=dt.datetime(2026,12,14,13,59,54)
        w._on_clock_tick()
        stamp[0]=dt.datetime(2026,12,14,13,59,55)
        w._on_clock_tick()
        assert w._hourly_tok_playback[0].is_playing
        stamp[0]=dt.datetime(2026,12,14,13,59,59)
    if exclude_hour:
        e.automatic_time_exclusions=[dict(annual_dates=['12-14'],days=[],schedules=[])]
    if exclude_news:
        from programme_exclusions import make_config
        e.informativo_exclusions=make_config({},[dict(annual_dates=['12-14'],hours=None)])
    if cold_news:
        import scheduled_audio_prep
        original_open = sf.SoundFile
        prep_open = scheduled_audio_prep._open_reader
        original_raw_open = builtins.open
        delayed_threads = set()
        def delay_open(path):
            if str(path) == str(bulletin) and threading.current_thread() is not threading.main_thread():
                ident = threading.get_ident()
                if ident not in delayed_threads:
                    delayed_threads.add(ident)
                    time.sleep(.36)
        def slow_playback(file, *args, **kwargs):
            delay_open(file)
            return original_open(file, *args, **kwargs)
        def slow_prepare(file):
            delay_open(file)
            return prep_open(file)
        def slow_raw_file(file, *args, **kwargs):
            delay_open(file)
            return original_raw_open(file,*args,**kwargs)
        sf.SoundFile = slow_playback
        scheduled_audio_prep._open_reader = slow_prepare
        builtins.open = slow_raw_file
    if cold_news or renewed_news:
        w._on_clock_tick()
        ready_at = time.monotonic()+(.90 if renewed_news else .65)
        while time.monotonic()<ready_at:
            app.processEvents(); w._on_clock_tick(); time.sleep(.03)
        if renewed_news:
            from scheduled_audio_prep import playback_cache_key, PreparedStream
            prep = w._informativo_audio_prep
            old_key = playback_cache_key(str(bulletin))
            with prep._lock:
                assert prep._ready is not None and prep._ready[1]==old_key
                if long_renewed_news:
                    assert isinstance(prep._ready[2],PreparedStream)
                    assert isinstance(prep._ready[2]._media._raw,io.BytesIO), 'la precarga no debe retener el MP3 en disco'
            replacement=root/'replacement.mp3'
            t=np.arange(round(fs*.7))/fs
            y=add_fixture_marker(.26*np.sin(2*np.pi*news_freq*t),fs,outgoing=False)
            sf.write(replacement,np.column_stack((y,y)),fs)
            os.replace(replacement,bulletin)  # same published filename, different actual contents
            assert playback_cache_key(str(bulletin)) != old_key
        with lk:
            sample_offset=sum(map(len,full_chunks))
            chunks.clear()
            trace_clock.reset_blocks()
    w._on_clock_tick();stamp[0]=dt.datetime(2026,12,14,14);w._on_clock_tick()
    if not (missing or exclude_hour or exclude_news):
        assert w._protected_hourly_in_progress()
        assert len(w._pending_scheduled_events)==(3 if '--posiciones' in arguments else 1)+int(with_promos) and not dispatched
        assert w._pending_scheduled_events[0]['_after_hourly_voice']
        assert w._pending_scheduled_events[0]['_informativo_due'] and '_planner_position_rank' not in w._pending_scheduled_events[0]
        assert [ev['_planner_position_rank'][1] for ev in list(w._pending_scheduled_events)[1:] if not ev.get('_promo_quantity')] == ([0, 1] if '--posiciones' in arguments else [])
    end=time.monotonic()+(9.0 if with_toks else 3.0 if with_promos else 2.25)
    while time.monotonic()<end:trace_clock.poll_ui(app);time.sleep(.005)
    with lk:
        pcm=np.concatenate(chunks)
        full_pcm=np.concatenate(full_chunks) if fixture_full_enabled else None
    if full_pcm is not None:
        assert np.array_equal(full_pcm[sample_offset:sample_offset+len(pcm)],pcm)
        win=round(fs*.005); ts=np.arange(win)/fs
        sine_basis=np.array([np.cos(2*np.pi*1000*ts),np.sin(2*np.pi*1000*ts)]).T
        tone=np.linalg.norm(full_pcm[:len(full_pcm)//win*win].reshape(-1,win)@np.linalg.pinv(sine_basis).T,axis=1)
        def tracks(above):
            return np.flatnonzero(np.diff(np.r_[False,above,False])).reshape(-1,2)
        spans=tracks(tone>.12)
        print('FULL-TICKS',dict(rate=fs,original_crop_sample=sample_offset,window_ms=1000*win/fs,
             spans_samples=(spans*win).tolist(),duration_ms=np.round(np.diff(spans)[:,0]*win*1000/fs,2).tolist()),flush=True)
        if pip_submitted:
            pip_input=np.concatenate(pip_submitted)
            print('PIP-INPUT-CLEAR-EVIDENCE',dict(input_samples=len(pip_input),expected_samples=round(5.5*fs),
                     buffer_frames_at_clear=pip_clear),flush=True)
            if len(spans)!=6 or (spans[-1,1]-spans[-1,0])*win<.490*fs:
                write_fixture_capture('mix','full-capture pip width differs',full_pcm)
                write_fixture_capture('pip-input','full-capture pip width differs',pip_input)

    n=round(fs*.01);t=np.arange(n)/fs
    windows=pcm[:len(pcm)//n*n].reshape(-1,n)
    diag_basis=np.array([fn(2*np.pi*f*t) for f in (317,news_freq) for fn in (np.sin,np.cos)]).T
    diag_level=np.linalg.norm((windows@np.linalg.pinv(diag_basis).T).reshape(-1,2,2),axis=2)
    diag_voice=np.flatnonzero(diag_level[:,0]>.044)
    diag_next=np.flatnonzero(diag_level[:,1]>.044)
    trace_clock.dump(fs,int(diag_voice[-1]+1)*n if len(diag_voice) else None,
                     int(diag_next[0])*n if len(diag_next) else None)
    # Fit the frequencies jointly to remove spectral leakage from finite windows.
    frequencies = (317,news_freq,761) + ((1031,) if renewed_news else ()) + ((1000,) if with_toks else ())
    basis=np.array([fn(2*np.pi*f*t) for f in frequencies for fn in (np.sin,np.cos)]).T
    coefficients=windows@np.linalg.pinv(basis).T
    bands=np.linalg.norm(coefficients.reshape(-1,len(frequencies),2),axis=2)
    voice,news,promos=[np.flatnonzero(bands[:,i]>.075) for i in range(3)]
    if renewed_news:
        assert np.max(bands[:,3])<.025, ('sonó el boletín antiguo',float(np.max(bands[:,3])))
        print('PASS boletín renovado: solo el MP3 nuevo y después de la voz',flush=True)
    if exclude_news:
        assert len(voice)>=92 and not len(news) and not any(dispatched), (voice,news,dispatched)
        print('PASS exclusión anual del informativo deja íntegra la locución horaria',flush=True)
        encoder_manager.encoders=[];e.shutdown()
        sys.exit(0)
    if with_promos:
        assert len(promos)>=38 and verified_disjoint_handoff(pcm, fs, (news_freq,761), news, promos, n), (promos, news)
        # The 700 ms synthetic bulletin must retain its tail before the promo
        # reuses the event deck. Allow only the two boundary windows of the
        # 10 ms frequency estimator, not a shorter bulletin.
        exact_dispatches = dispatched.count(e.informativo_events[0]['_informativo_transfer'])
        assert len(news)>=68 and exact_dispatches==1, (len(news), exact_dispatches, news, promos)
        print('PASS BULLETIN-TAIL-THEN-PROMO', dict(bulletin_ms=len(news)*10, dispatched=exact_dispatches,
              promo_ms=[int(10*promos[0]),int(10*(promos[-1]+1))]), flush=True)
        print('PASS Promo después de locución e informativo; promo_ms', [int(10*promos[0]),int(10*(promos[-1]+1))],flush=True)
    assert len(news)>=62 and dispatched.count(e.informativo_events[0]['_informativo_transfer'])==1
    assert w.list_tracks.count()==0
    if missing or exclude_hour:
        assert not len(voice)
        if exclude_hour:
            print('PASS exclusión anual de la locución deja salir el informativo',flush=True)
    else:
        if not with_toks and len(voice) and len(news) and news[0] <= voice[-1]:
            print('HANDOFF voice/news', handoff_fit(pcm, fs, (317,news_freq), voice, news, n), flush=True)
        if cold_news:
            gap_ms = int(news[0]-voice[-1]-1)*10
            print('Boletín frío: PCM entre fin de voz y primer boletín',gap_ms,'ms',flush=True)
            assert gap_ms <= 80, gap_ms
        assert len(voice)>=92 and news[0]-voice[-1]<=15,(voice,news)
        if renewed_news or with_toks:
            actual_voice,actual_news=[np.concatenate(traces[str(path)]) for path in (hour,bulletin)]
            assert len(actual_voice)>=round(fs*.95) and len(actual_news)>=round(fs*.64)
            result=verified_decoded_cut(pcm,fs,actual_voice,actual_news,int(voice[-1]+1)*n,int(news[0])*n)
            assert result['gap_samples']>=0 and 'shared' not in result,result
            if with_toks:
                # A periodic sine fit can assign the same error to several adjacent
                # boundaries. Require a uniquely located witness from the actual
                # decoded signals, and prove it would detect a one-sample error.
                for delta in (-1,0,1):
                    w_start = len(actual_voice) + delta
                    witness = np.zeros(w_start+len(actual_news),dtype=np.float32)
                    witness[:len(actual_voice)] += actual_voice
                    witness[w_start:] += actual_news
                    measured = decoded_boundary(witness,fs,actual_voice,actual_news,len(actual_voice),w_start)
                    assert measured['gap_samples']==delta,(delta,measured)
                assert result['gap_samples']==0,result
                print('PASS tocks y voz antes del boletín: empalme sin una sola muestra de hueco o solape',result,flush=True)
            else:
                print('PASS boletín renovado tras voz: frontera sobre PCM entregado',result,flush=True)
        else:
            assert verified_disjoint_handoff(pcm, fs, (317,news_freq), voice, news, n), (voice,news)
            shared = np.flatnonzero((bands[:,0]>.06)&(bands[:,1]>.06))
            if len(shared):
                assert len(shared)==1
                voice_low,news_low=[np.flatnonzero(bands[:,i]>.06) for i in (0,1)]
                assert verified_disjoint_handoff(pcm, fs, (317,news_freq), voice_low, news_low, n)
        if with_toks:
            prefix=bands[:max(0,voice[-1]-1),1]
            idx=int(np.argmax(prefix))
            pip_idx=np.flatnonzero(bands[:voice[0],-1]>.08)
            def pulse_windows(hits):
                mask=np.isin(np.arange(int(voice[0])),hits)
                return (np.flatnonzero(np.diff(np.r_[False,mask,False])).reshape(-1,2)*10).tolist()
            print('RESIDUE-LOCATION',dict(peak_ms=idx*10,peak=float(prefix[idx]),toque_amplitude=float(bands[idx,-1]),
                before_voice=bool(idx<voice[0]),voice_first_ms=int(voice[0])*10,
                pitch_residual_during_voice=float(bands[voice[0]:voice[-1]-1,1].max()),
                inferred_pcm_news_begin_sample=result['new_start'], full_capture_peak_sample=sample_offset+idx*n,
                pips_above_threshold_intervals_ms=pulse_windows(pip_idx)),flush=True)
        assert np.max(bands[:max(0,voice[-1]-1),1])<.025,(voice,news,bands[:voice[-1]+1,1].max())
    print('PASS transferred hidden M3U:',hour_format, 'Inmediato' if immediate else 'Retardado',
          'hour absent' if missing or exclude_hour else 'hour ends before bulletin',
          'hour_ms',None if missing or exclude_hour else [int(10*voice[0]),int(10*(voice[-1]+1))],'bulletin_ms',[int(10*news[0]),int(10*(news[-1]+1))],flush=True)
encoder_manager.encoders=[];e.shutdown()
