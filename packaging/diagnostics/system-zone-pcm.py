"""Off-air check of a Madrid clock feeding a receiver in Costa Rica."""
import faulthandler
faulthandler.dump_traceback_later(30)
import datetime as dt
from pathlib import Path
import sys
import os
import tempfile
import threading
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import numpy as np
import soundfile as sf
from PySide6.QtWidgets import QApplication
import struct
import main_app as m
from stream_encoder import encoder_manager

if getattr(sys, 'frozen', False):
    if os.environ.get('GITHUB_ACTIONS') != 'true' or os.environ.get('RUNNER_ENVIRONMENT') != 'github-hosted' or not m.PROFILE_NAME:
        raise SystemExit('Disposable Windows CI profile required')
    def no_external_services(*args, **kwargs):
        pass
    for name in ('_startup_services', '_start_configured_remote_server', '_start_remote_services', '_check_updates'):
        setattr(m.RadioAutomationMainWindow, name, no_external_services)
    assert m.native_clock.AVAILABLE and m.native_clock.CHAIN_AVAILABLE
    print('Frozen Broadcaster modules, native clock and mixer loaded', flush=True)

hour_format = int(sys.argv[sys.argv.index('--hour-format')+1]) if '--hour-format' in sys.argv else 24
immediate = '--retardado' not in sys.argv
missing = '--missing-hour' in sys.argv
coincident = '--coincident' in sys.argv
def transition_alignment(pcm, fs, first, last):
    """Find the sample split between two clean tones near the bin boundary."""
    lo, hi = max(0, first - round(.025 * fs)), min(len(pcm), last + round(.025 * fs))
    y = np.asarray(pcm[lo:hi], dtype=np.float64)
    t = np.arange(len(y)) / fs
    design = [np.column_stack((np.sin(2*np.pi*f*t), np.cos(2*np.pi*f*t))) for f in (317, 1031)]
    # Fit each tone to steady audio on its own side; keep its phase through the boundary.
    edge = round(.015 * fs)
    models = [a @ np.linalg.lstsq(a[region], y[region], rcond=None)[0]
              for a, region in zip(design, (slice(None, edge), slice(-edge, None)))]
    left = np.r_[0., np.cumsum((y-models[0])**2)]
    right = np.r_[0., np.cumsum((y-models[1])**2)]
    mid = np.r_[0., np.cumsum(y*y)]
    # Allow a silent gap, but never model voice and bulletin at the same sample.
    # Evaluate every candidate pair within this narrow boundary window.
    starts = np.arange(edge, len(y)-edge+1)
    lcost = left[starts]-mid[starts]
    best_left = np.minimum.accumulate(lcost)
    cost = best_left + mid[starts] + right[-1]-right[starts]
    b = int(np.argmin(cost))
    a = int(np.argmin(lcost[:b+1]))
    rms = float(np.sqrt(max(0.,cost[b])/len(y)))
    error = y - np.r_[models[0][:starts[a]], np.zeros(starts[b]-starts[a]), models[1][starts[b]:]]
    peak = float(np.max(np.abs(error)))
    if rms >= .020 or peak >= .095:
        raise AssertionError(f'Boundary does not fit a clean handoff: RMS={rms:.4f}, peak={peak:.4f}')
    return lo+int(starts[a]), lo+int(starts[b]), rms, peak


print('Clock fixture: creating Qt window',flush=True)
app=QApplication([]); w=m.RadioAutomationMainWindow(); e=w.audio_engine
try:
    w._presenter_timer.stop(); w.clock_timer.stop(); w._tone_timer.stop()
    m.accessibility.speak_player=lambda *a,**kw:None
    m.native_clock.configure_chain(dict(send=True,follow=True,source=0),{0:'Origin'})
    session=m.native_clock.chain_session(0)
    marker=m.native_clock.chain_packet()[:12]
    def stamp(h,mn,second=0):
        d=dt.datetime(2026,12,14,h,mn,second,tzinfo=dt.timezone.utc)
        assert m.native_clock.chain_accept(0,session,marker+struct.pack('!QI',round(d.timestamp()*1e6),90000))
    stamp(16,59,59)
    encoder_manager.stop_auto_connect()
    chunks=[]; dispatched=[]; lk=threading.Lock()
    class Sink:
        _op_lock=threading.RLock(); id='fixture'; is_connected=True; processed=True; volume=100; auto_connect=False; send_metadata=False
        def send_audio(self,block,*a,**kw):
            with lk: chunks.append(block[:,0].copy())
        def disconnect(self,*a,**kw): pass
    encoder_manager.encoders=[Sink()]
    encoder_manager.send_audio=lambda wet,**k:encoder_manager.encoders[0].send_audio(wet)
    original_execute=w._execute_event_action
    def trace(ev):
        dispatched.append(ev.get('_informativo_transfer'));return original_execute(ev)
    w._execute_event_action=trace
    fs=e.master_bus.sample_rate
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp); hour=root/('h11m00.wav'); bulletin=root/'bulletin.wav'; m3u=root/'bulletin.m3u'
        for p,f,length in ((hour,317,1.0),(bulletin,1031,.7)):
            if p==hour and missing:continue
            t=np.arange(round(fs*length))/fs;y=.26*np.sin(2*np.pi*f*t); sf.write(p,np.column_stack((y,y)),fs)
        m3u.write_text('bulletin.wav\n',encoding='utf-8')
        original=dict(name='Informativo aislado',action='Reproducir Archivo de Audio...',param=str(m3u),kind='Normal',
                     schedules=[dict(time='11:00:00' if coincident else '11:01:00',days=[0])],immediate=immediate)
        e.scheduled_events=[original]
        e.time_announcement_enabled=True;e.time_announcement_format=hour_format
        e.time_announcement_folder=str(root);e.manual_time_folder='';e.automatic_time_minutes=[0];e.automatic_time_exclusions=[]
        e.toks_settings['enabled']=False;e.fade_settings['enabled']=False;e.time_fades['enabled']=False
        w._on_clock_tick();stamp(17,0);w._on_clock_tick()
        with lk: chunks.clear()
        assert not dispatched
        if coincident: assert w._protected_hourly_in_progress() and len(w._pending_scheduled_events)==1
        end=time.monotonic()+2.45
        first=time.monotonic(); ticked=False
        while time.monotonic()<end:
            app.processEvents();time.sleep(.005)
            if not coincident and not ticked and time.monotonic()-first>1.25:
                stamp(17,1);w._on_clock_tick();ticked=True
        with lk: pcm=np.concatenate(chunks)
        n=round(fs*.01);t=np.arange(n)/fs
        windows=pcm[:len(pcm)//n*n].reshape(-1,n)
        # Fit both frequencies jointly to remove spectral leakage from finite windows.
        basis=np.array([fn(2*np.pi*f*t) for f in (317,1031) for fn in (np.sin,np.cos)]).T
        coefficients=windows@np.linalg.pinv(basis).T
        bands=np.linalg.norm(coefficients.reshape(-1,2,2),axis=2)
        voice,news=[np.flatnonzero(bands[:,i]>.075) for i in range(2)]
        assert len(news)>=62 and dispatched==[None]
        assert w.list_tracks.count()==0
        if missing:
            assert not len(voice)
        else:
            assert len(voice)>=92 and 0<=news[0]-voice[-1]<=40,(voice,news)
            simultaneous=np.flatnonzero((bands[:,0]>.06)&(bands[:,1]>.06))
            if news[0]-voice[-1]<=2:
                assert all(abs(k-news[0])<=1 for k in simultaneous), simultaneous
                result=transition_alignment(pcm,fs,int(voice[-1])*n,(int(news[0])+1)*n)
                print('Clock/PCM boundary samples, residual RMS and peak:',result,flush=True)
            else:
                assert not len(simultaneous), simultaneous
            assert np.max(bands[:max(0,voice[-1]-1),1])<.025,(voice,news,bands[:voice[-1]+1,1].max())
        print('PASS principal in Madrid, receiver system in Costa Rica:',hour_format, 'Inmediato' if immediate else 'Retardado',
              'hour absent' if missing else 'hour ends before bulletin',
              'hour_ms',None if missing else [int(10*voice[0]),int(10*(voice[-1]+1))],'bulletin_ms',[int(10*news[0]),int(10*(news[-1]+1))],flush=True)
finally:
    print("Clock fixture: shutting down",flush=True)
    encoder_manager.encoders=[]
    try:
        e.shutdown()
    finally:
        faulthandler.cancel_dump_traceback_later()
