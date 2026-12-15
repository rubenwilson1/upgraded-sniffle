"""Measure both boundaries with synthetic audio through the actual programme mix."""
from pathlib import Path
import os, sys, tempfile, time, threading
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import numpy as np
import soundfile as sf
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QObject, Qt, Signal
# A fresh disposable profile is needed even when the runner already has app data.
profile = tempfile.TemporaryDirectory(prefix='srb-handoff-', ignore_cleanup_errors=True)
os.environ['LOCALAPPDATA'] = profile.name
sys.argv += ['--profile', 'HandoffDiagnostic']
import accessibility_manager
with patch.object(accessibility_manager.AccessibilityManager, '_init_speech', lambda self: None):
    import main_app as m
sys.excepthook = sys.__excepthook__
import player
from stream_encoder import encoder_manager

app = QApplication([])
for method in ('_startup_services','_start_configured_remote_server','_start_remote_services','_check_updates'):
    setattr(m.RadioAutomationMainWindow, method, lambda *a, **k: None)
m.accessibility.speak_player = lambda *a, **k: None
w = m.RadioAutomationMainWindow()
e = w.audio_engine
for name in ('clock_timer','_presenter_timer','_tone_timer'):
    getattr(w,name).stop()
encoder_manager.stop_auto_connect()
frames=[]; lock=threading.Lock()
class Sink:
    _op_lock=threading.RLock(); id='fixture'; is_connected=True; processed=True; volume=100; auto_connect=False; send_metadata=False
    def send_audio(self,x,*a,**k):
        with lock: frames.append(x[:,0].copy())
    def disconnect(self,*a,**k): pass
sink=Sink(); encoder_manager.encoders=[sink]; encoder_manager.send_audio=lambda wet,**k:sink.send_audio(wet)
fade_in,fade_out,overlap = map(float,os.environ.get('SRB_FIXTURE_FADES','.25,.25,.25').split(','))
curve = os.environ.get('SRB_FIXTURE_CURVE','linear')
e.fade_settings.update(enabled='--fade' in sys.argv,curve=curve,
                       **{'in':fade_in,'out':fade_out,'overlap':overlap},trim_silence=False)
saved_fades=dict(e.fade_settings)
e.time_announcement_enabled=False
marks=[]
orig=w._execute_event_action
def execute(ev):
    marks.append(ev.get('name')); return orig(ev)
w._execute_event_action=execute
fs=e.master_bus.sample_rate
try:
    with tempfile.TemporaryDirectory() as td:
        root=Path(td); files=[]; frequencies=(317,1031,487)
        for name,hz in zip(('initial','event','return'),frequencies):
            p=root/(name+'.wav'); a=.27*np.sin(2*np.pi*hz*np.arange(2*fs)/fs); sf.write(p,np.column_stack((a,a)),fs); files.append(str(p))
        delay=float(os.environ.get('SRB_FIXTURE_OPEN_DELAY', '0'))
        original_sf=player.sf.SoundFile
        original_cached=player._take_preloaded_audio
        if '--prepared-incoming' in sys.argv:
            prepared = {path: sf.read(path, dtype='float32', always_2d=True) for path in files[1:]}
            player._take_preloaded_audio=lambda path: prepared.get(path) or original_cached(path)
        openings=[]
        ramps=[]
        starts_config=[]
        def open_media(path,*args,**kwargs):
            if delay and str(path) in files[1:] and '_run' in threading.current_thread().name:
                target=Path(path).stem
                openings.append(target)
                if target!='return' or '--warm-return' not in sys.argv:
                    time.sleep(delay)
            return original_sf(path,*args,**kwargs)
        player.sf.SoundFile=open_media
        w._playlist_replace([files[0],files[2]], None, w.deck_principal_list, announce=False)
        w.list_tracks.setCurrentRow(0); w.deck_principal_list.setCurrentRow(0)
        secondary_switch = '--s-to-s' in sys.argv
        event_m3u = '--event-m3u' in sys.argv
        event_pair = '--event-pair' in sys.argv
        if event_m3u:
            playlist = root/'event.m3u'
            playlist.write_text('#EXTM3U\n' + '\n'.join(files[1:]) + '\n', encoding='utf-8')
        cross_deck = '--p-to-s' in sys.argv or '--s-to-p' in sys.argv or secondary_switch
        if cross_deck and '--ready-first' in sys.argv:
            # Prototype only: intercept the real manual route's eager outgoing fade.
            # Apply the same fade on the GUI thread when the incoming player submits PCM.
            # Keep token ownership so a replaced source can never be stopped by a late callback.
            class Ready(QObject):
                commit = Signal(object)
            ready=Ready()
            existing_fade=w._stop_decks_with_fade
            existing_ramp=w._fade_out_decks_then
            def trace_ramp(seconds,after,decks=None,curve='linear'):
                ramps.append((seconds,curve))
                return existing_ramp(seconds,after,decks=decks,curve=curve)
            w._fade_out_decks_then=trace_ramp
            ready.commit.connect(lambda owners: existing_fade([d for d,k in owners if d._play_token==k]), Qt.QueuedConnection)
            pending=[]
            w._stop_decks_with_fade=lambda decks: pending.extend((d,d._play_token) for d in decks if d.is_playing)
            original_start=player.AudioPlayerDeck.play_track
            def start_track(deck,*args,**kwargs):
                owners=tuple((d,k) for d,k in pending if d is not deck)
                pending.clear()
                previous=kwargs.get('on_started')
                starts_config.append((kwargs.get('fade_in'),kwargs.get('fade_curve')))
                def started():
                    if owners: ready.commit.emit(owners)
                    if previous is not None: previous()
                return original_start(deck,*args,**dict(kwargs,on_started=started))
            player.AudioPlayerDeck.play_track=start_track
        if cross_deck:
            outbound = '--p-to-s' in sys.argv
            entries = files[:2] if secondary_switch else [files[1] if outbound else files[0]]
            w.deck_sintonias_list.set_tracks([(path, 'Synthetic Sintonías') for path in entries])
            w.deck_sintonias_list.setCurrentRow(0)
            if outbound:
                w._play_deck(1)
            else:
                w._play_sintonias(manual=True)
        else:
            w._play_deck(1)
        start=time.monotonic(); fired=False; followup=False
        while time.monotonic()-start<(max(1.9, .9+2*delay) if cross_deck else 6.2+4*delay):
            app.processEvents(); time.sleep(.003)
            if event_pair and fired and not followup and time.monotonic()-start>=1.0:
                followup=True
                w._pending_scheduled_events.append(dict(ev, name='fixture consecutive', param=files[2], immediate=False))
            if not fired and time.monotonic()-start>=.6:
                fired=True
                if cross_deck:
                    if secondary_switch:
                        w.deck_sintonias_list.setCurrentRow(1)
                        w._play_sintonias(manual=True)
                    elif outbound:
                        w._play_sintonias(manual=True)
                    else:
                        w.list_tracks.setCurrentRow(1)
                        w.deck_principal_list.setCurrentRow(1)
                        w._play_deck(1)
                    continue
                ev=dict(name='fixture boundary',action='Reproducir Archivo de Audio...',kind='Normal',param=str(playlist) if event_m3u else files[1],immediate='--immediate' in sys.argv)
                if '--pending-button' in sys.argv:
                    w._pending_scheduled_events.append(ev)
                    w._run_first_pending(require_focus=False)
                else:
                    (w._execute_immediate_event if ev['immediate'] else w._execute_scheduled_event)(ev)
        assert marks==([] if cross_deck else ['fixture boundary','fixture consecutive'] if event_pair else ['fixture boundary']), marks
        with lock: x=np.concatenate(frames)
        n=round(fs*.01); t=np.arange(n)/fs
        basis=np.array([fn(2*np.pi*f*t) for f in frequencies for fn in (np.sin,np.cos)]).T
        band=np.linalg.norm((x[:len(x)//n*n].reshape(-1,n)@np.linalg.pinv(basis).T).reshape(-1,3,2),axis=2)
        def spans(x):
            bound=np.flatnonzero(np.diff(np.r_[False, x, False])).reshape(-1,2)
            return [(int(a),int(b)) for a,b in bound if b-a>=4]
        if cross_deck:
            paths=(0,1 if outbound or secondary_switch else 2)
            runs=[spans(band[:,i]>.045) for i in paths]
            assert all(runs) and runs[1][0][0]>runs[0][0][0],runs
            assert e.fade_settings==saved_fades
            if '--ready-first' in sys.argv:
                expected_out=(fade_out if saved_fades['enabled'] else 0.,curve)
                expected_in=(fade_in if saved_fades['enabled'] else 0.,curve)
                assert ramps==[expected_out],ramps
                assert len(starts_config)==2 and starts_config[-1]==expected_in,starts_config
                print('configured ramp once',ramps,'incoming envelope',starts_config[-1],flush=True)
            print('Sintonías → Sintonías' if secondary_switch else 'Principal → Sintonías' if outbound else 'Sintonías → Principal',
                  'ready first', '--ready-first' in sys.argv,'fade', e.fade_settings['enabled'],'open delay ms',round(delay*1000),
                  'prepared incoming', '--prepared-incoming' in sys.argv, 'worker opens',openings,'gap ms',10*(runs[1][0][0]-runs[0][0][1]),flush=True)
            sys.exit(0)
        runs=[spans(band[:,i]>.045) for i in range(3)]
        assert all(runs),runs
        indexes=[np.concatenate([np.arange(a,b) for a,b in spans]) for spans in runs]
        assert all(len(v) for v in indexes),[len(v) for v in indexes]
        starts=[v[0][0] for v in runs]; stops=[v[0][1]-1 for v in runs[:2]]
        assert starts[0]<starts[1]<starts[2],runs
        print('mode', 'M3U interno' if event_m3u else 'Eventos consecutivos' if event_pair else 'Pendiente explícito' if '--pending-button' in sys.argv else ('Inmediato' if '--immediate' in sys.argv else 'Esperar'), 'configured fades',e.fade_settings['enabled'],'synthetic open delay ms',round(delay*1000),'injected-stall return removed', '--warm-return' in sys.argv, 'prepared incoming', '--prepared-incoming' in sys.argv, 'worker opens',openings,'PCM onset ms', [10*i for i in starts], 'boundary relative to outgoing last audible bin ms', [10*(starts[i+1]-stops[i]-1) for i in range(2)],flush=True)
finally:
    encoder_manager.encoders=[]; e.shutdown()
    profile.cleanup()
