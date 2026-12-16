"""PCM characterization of automatic Principal handoffs, with an isolated profile."""
from argparse import ArgumentParser
from pathlib import Path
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

p = ArgumentParser(description='Isolated presenter handoff and PCM discontinuity check')
p.add_argument('scenario', choices=('off','missing','invalid','silent','not-yet-audible'))
p.add_argument('--ramp', type=int, default=1000)
p.add_argument('--up', type=int)
p.add_argument('--expected-clean', action='store_true')
p.add_argument('--open-delay', type=float, default=0)
p.add_argument('--bed', action='store_true')
p.add_argument('--bed-delay', type=float, default=0)
a=p.parse_args()
with tempfile.TemporaryDirectory(prefix='srb-player-overlap-') as tmp:
    root=Path(tmp)
    tempfile.tempdir=tmp
    os.environ.update(LOCALAPPDATA=tmp, APPDATA=tmp, SRB_MAIN_DATA_DIR=tmp)
    sys.argv[:]=[sys.argv[0], '--profile', 'PlayerHandoffLab']
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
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
    lock=threading.Lock(); pcm=[]
    class Sink:
        _op_lock=threading.RLock(); id='fixture'; is_connected=True; processed=True
        volume=100; auto_connect=False; send_metadata=False
        def send_audio(self,x,*_,**__):
            with lock: pcm.append(x[:,0].copy())
        def disconnect(self,*_,**__): pass
    sink=Sink(); encoder_manager.encoders=[sink]
    encoder_manager.send_audio=lambda wet,**_: sink.send_audio(wet)
    try:
        import datetime as dt
        import presentador
        from contextlib import ExitStack
        fs=e.master_bus.sample_rate
        snd=root/'voice';snd.mkdir()
        def tone(path,duration,freq,level,edge=0):
            t=np.arange(round(duration*fs))/fs
            x=level*np.sin(2*np.pi*freq*t)
            if edge:
                count=round(edge*fs)
                x[:count]*=np.linspace(0,1,count);x[-count:]*=np.linspace(1,0,count)
            sf.write(path,np.column_stack((x,x)),fs)
        playlist=[root/f'{letter}.wav' for letter in 'ABCD']
        song_frequencies=[317,1031,487,601]
        voice_hz=1741
        for file,song_hz in zip(playlist,song_frequencies):
            tone(file,4,song_hz,.55,.003)
            if a.scenario=='invalid':
                (snd/file.name).write_bytes(b'not a WAV')
            if a.scenario=='silent':
                sf.write(snd/file.name,np.zeros((round(.75*fs),2)),fs)
            if a.scenario=='not-yet-audible':
                tone(snd/file.name,5,voice_hz,.28,.010)
                pcm_voice,_=sf.read(snd/file.name)
                pcm_voice[:round(4.35*fs)] = 0
                sf.write(snd/file.name,pcm_voice,fs)
        now=dt.datetime(2026,12,15,14)
        r=presentador.new_rule('Fixture presenter')
        r['schedules'] = [dict(days=[now.weekday()], start='13:00', end='15:00',
                               profile={'music_folders': [str(root)]})]
        r['songs'].update(folder=str(snd),own_folder=str(snd),level=30,down_ms=a.ramp,up_ms=a.ramp if a.up is None else a.up)
        if a.bed:
            bed=root/'background';bed.mkdir()
            tone(bed/'fondo.wav',5,233,.10,.020)
            r['songs']['backgrounds']=str(bed)
        e.presenter_settings['rules']=[] if a.scenario=='off' else [r]
        e.time_announcement_enabled=False;e.toks_settings['enabled']=False
        e.fade_settings.update(enabled=True,curve='linear',**{'in':.2,'out':.5,'overlap':.5},trim_silence=False)
        w._playlist_replace([str(file) for file in playlist],None,w.deck_principal_list,announce=False)
        log=[]; begin=time.monotonic()
        base_open=sf.SoundFile
        def open_file(*args,**kwargs):
            if args and isinstance(args[0], (str,Path)) and Path(args[0]).parent == snd:
                time.sleep(a.open_delay)
            return base_open(*args,**kwargs)
        baseline_pad=e.master_bus._pisador_ramp_step
        change=[1.0]
        def pad(target,*args,**kwargs):
            if target!=change[0]:
                note("pad target",target);change[0]=target
            return baseline_pad(target,*args,**kwargs)
        def note(*what): log.append((round(1000*(time.monotonic()-begin)),*what))
        original_play=player.AudioPlayerDeck.play_track
        def play(d,path,*args,**kwargs):
            note('play',d.deck_num,Path(path).name)
            return original_play(d,path,*args,**kwargs)
        real_render=presentador.render_with_background
        def render(voice,bg,out):
            note('bed begin',Path(voice).name)
            if a.bed_delay:
                time.sleep(a.bed_delay)
            try:
                return real_render(voice,bg,out)
            finally:
                note('bed end',Path(voice).name)
        orig_clear=e.master_bus.clear_source
        def clear(key):
            if key==e.player_intro.source_id:
                note('clear-intro',e.player_intro.is_playing,round(e.player_intro.position_seconds,3))
            return orig_clear(key)
        original_stop=e.player_intro.stop
        def stop():
            if e.player_intro.is_playing:
                note('stop-active-intro',round(e.player_intro.position_seconds,3))
            return original_stop()
        with ExitStack() as stack:
            stack.enter_context(patch.object(player.AudioPlayerDeck,'play_track',play))
            if a.bed:
                stack.enter_context(patch.object(presentador,'render_with_background',render))
            stack.enter_context(patch.object(m.native_clock,'now',return_value=now))
            if a.open_delay:
                stack.enter_context(patch.object(player.sf,'SoundFile',open_file))
            stack.enter_context(patch.object(e.master_bus,'clear_source',clear))
            stack.enter_context(patch.object(e.player_intro,'stop',stop))
            stack.enter_context(patch.object(e.master_bus,'_pisador_ramp_step',pad))
            w.list_tracks.setCurrentRow(0);w.deck_principal_list.setCurrentRow(0);w._play_deck(1)
            until=time.monotonic()+13.2
            while time.monotonic()<until:
                app.processEvents();time.sleep(.003)
        with lock: x=np.concatenate(pcm)
        assert e.master_bus._ndriver is not None and e.master_bus._npumped_driver is not None
        n=round(.01*fs); freqs=np.array([*song_frequencies,*([voice_hz] if a.scenario=="not-yet-audible" else [])]); ph=2*np.pi*np.arange(n)[:,None]*freqs[None,:]/fs
        basis=np.column_stack((np.sin(ph),np.cos(ph)))
        coeff=x[:len(x)//n*n].reshape(-1,n)@np.linalg.pinv(basis).T
        levels=np.hypot(coeff[:,:len(freqs)],coeff[:,len(freqs):])
        detected=[]
        for i in range(4):
            above=np.r_[False, levels[:,i] > .065, False]
            runs=np.flatnonzero(above[1:] != above[:-1]).reshape(-1,2)
            hit=next(((int(lo),int(hi)) for lo,hi in runs if hi-lo>=8), None)
            assert hit,(i,log)
            detected.append(hit[0])
        peak=[]
        if a.scenario=='not-yet-audible':
            audible=np.r_[False, levels[:,4] > .035, False]
            spans=np.flatnonzero(audible[1:] != audible[:-1]).reshape(-1,2)
            assert not any(hi-lo>=5 for lo,hi in spans),(spans,log)
            cuts=[m[2] for m in log if m[1]=='stop-active-intro']
            assert len(cuts)==3 and max(cuts)<4.35, (cuts,log)
        for j in detected[1:]:
            row=[]
            for l,r in ((-35,25),(65,225),(25,65)):
                d=np.abs(np.diff(x[(j+l)*n:(j+r)*n].astype(np.float64),n=2))
                imax=int(np.argmax(d))
                row.append((round(float(d[imax]),5),round(10*l+1000*imax/fs)))
            peak.append(row)
        if a.expected_clean or a.scenario != "not-yet-audible":
            assert all(row[0][0] < .04 for row in peak),(peak,log)
        if a.bed:
            assert len([item for item in log if item[1]=="bed end"]) == len(playlist),log
        # Con el declic del pad ningún escenario chasquea ya, ni con rampa 0 ms.
        if a.expected_clean or a.scenario != 'not-yet-audible':
            assert all(row[1][0] < .04 for row in peak),(peak,log)
        print('BEFORE VOICE',a.scenario,a.ramp,'music (10 ms)',detected,'pairs (maximum second diff, ms after incoming-song marker) [handoff, delay/silent, gap]',peak,'trace',log,flush=True)
    finally:
        encoder_manager.encoders = []
        try:
            e.shutdown()
            print('PASS Presenter PCM fixture engine shutdown', flush=True)
        finally:
            # Windows cannot delete the temporary profile while this fixture's
            # RotatingFileHandler still holds error.log. Detach it first, so a
            # late log record cannot reopen it as the context deletes the folder.
            logger = logging.getLogger()
            for handler in tuple(logger.handlers):
                filename = getattr(handler, 'baseFilename', None)
                if filename and Path(filename).resolve().is_relative_to(root.resolve()):
                    logger.removeHandler(handler)
                    handler.close()
