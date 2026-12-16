"""PCM characterization of automatic Principal handoffs, with an isolated profile."""
from argparse import ArgumentParser
from pathlib import Path
import os
import sys
import tempfile
import threading
import time
from unittest.mock import patch

import numpy as np
import soundfile as sf
from PySide6.QtWidgets import QApplication

p=ArgumentParser(description='Check an actual automatic Presenter shift on a disposable playlist')
p.add_argument('scenario', choices=('off','without_music','with_music'))
p.add_argument('--expect-legacy-swap', action='store_true')
p.add_argument('--matched-voice', action='store_true')
p.add_argument('--wrong-slot', action='store_true')
p.add_argument('--random-row', action='store_true')
a=p.parse_args()
swap = a.expect_legacy_swap and a.scenario=='with_music'
expect_voice = a.matched_voice and not (a.wrong_slot or a.scenario=='without_music')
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
        def fixture(path,freq,duration):
            t=np.arange(round(duration*fs))/fs
            x=.25*np.sin(2*np.pi*freq*t)
            x[:100]*=np.linspace(0,1,100); x[-100:]*=np.linspace(1,0,100)
            sf.write(path,np.column_stack((x,x)),fs)
        reference=root/'reference'; album=reference/'album'; album.mkdir(parents=True)
        originals=[album/'A-orig.wav',root/'B-jingle.wav',root/'C-orig.wav']
        slot_folder=root/'slot-music';slot_folder.mkdir()
        imports=[slot_folder/x for x in ('D-suelta.wav','E-suelta.wav','F-suelta.wav')]
        for f,hz in zip([*originals,*imports],(317,829,487,1117,1381,1627)):
            fixture(f,hz,.90 if f==originals[1] else 2.3)
        paths=[str(f) for f in originals]; music=[str(f) for f in imports]
        if a.random_row:
            paths[0]=m.RANDOM_PREFIX+str(reference)
        m3u=root/'lista-guardada.m3u';m3u.write_text('#EXTM3U\n'+'\n'.join(paths)+'\n',encoding='utf-8');prior=m3u.read_bytes()
        w._playlist_replace(paths,str(m3u),w.deck_principal_list,announce=False)
        before=(w._get_playlist_items(),list(w._playlist_saved),w._playlist_file)
        now=dt.datetime(2026,12,15,18 if a.wrong_slot else 16)
        r=presentador.new_rule('Fixture')
        day_music=slot_folder if swap else reference
        r['schedules']=[dict(days=[now.weekday()],start='15:00',end='17:00',profile={'music_folders':[str(day_music)],'music_shuffle':False} if a.scenario=='with_music' else {}),
                        dict(days=[now.weekday()],start='17:00',end='19:00',profile={'music_folders':[str(slot_folder)],'music_shuffle':False})]
        if a.matched_voice:
            assert a.scenario!='off'
            voice=root/'locuciones';voice.mkdir()
            fixture(voice/originals[0].name,1901,.41)
            fixture(voice/originals[1].name,1973,.39)  # name match alone must not announce this jingle
            r['songs']['own_folder']=str(voice)
        e.presenter_settings['rules']=[] if a.scenario=='off' else [r]
        e.time_announcement_enabled=False;e.toks_settings['enabled']=False
        e.fade_settings.update(enabled=True,curve='linear',**{'in':.2,'out':.5,'overlap':.4},trim_silence=False)
        plays=[]
        original_play=player.AudioPlayerDeck.play_track
        def play(d,path,*args,**kwargs):
            plays.append((d.deck_num,Path(path).name))
            return original_play(d,path,*args,**kwargs)
        with ExitStack() as stack:
            stack.enter_context(patch.object(player.AudioPlayerDeck,'play_track',play))
            stack.enter_context(patch.object(m.native_clock,'now',return_value=now))
            w.list_tracks.setCurrentRow(0);w.deck_principal_list.setCurrentRow(0);w._play_deck(1)
            until=time.monotonic()+7.10
            while time.monotonic()<until:
                app.processEvents();time.sleep(.003)
        profile=root/'profile-capture.json'
        m.ConfigManager.save(e,playlist_items=w._get_playlist_items(),path=str(profile))
        persisted=m.native_json.loads(profile.read_text(encoding='utf-8'))['playlist']
        after=(w._get_playlist_items(),list(w._playlist_saved),w._playlist_file)
        assert before==(paths,paths,str(m3u)) and m3u.read_bytes()==prior
        assert after == ((music if swap else paths),paths,str(m3u)),(before,after)
        assert persisted==after[0],persisted
        wanted=([originals[0],imports[1],imports[2],imports[0]] if swap else originals)
        names=[name for d,name in plays if d in (1,5)]
        assert names[:len(wanted)]==[f.name for f in wanted],plays
        voices=[n for d,n in plays if d==6]
        assert bool(voices)==expect_voice and set(voices) <= {originals[0].name},plays
        with lock: x=np.concatenate(pcm)
        n=round(.04*fs)
        freqs=np.array((317,829,487,1117,1381,1627,1901)); ph=2*np.pi*np.arange(n)[:,None]*freqs[None,:]/fs
        basis=np.column_stack((np.sin(ph),np.cos(ph)))
        coeff=x[:len(x)//n*n].reshape(-1,n)@np.linalg.pinv(basis).T
        levels=np.hypot(coeff[:,:len(freqs)],coeff[:,len(freqs):]); heard=[bool(max(levels[:,j])>.12) for j in range(len(freqs))]
        assert heard[-1]==expect_voice,heard
        if not swap:
            assert heard[:3]==[True,True,True] and not any(heard[3:6]),heard
        assert heard[1] != (swap),heard
        jump=float(np.max(np.abs(np.diff(x[2*n:-2*n].astype(np.float64),n=2))))
        print('RESULT',a.scenario,'wrong_slot',a.wrong_slot,'random_row',a.random_row,'max_second_difference',round(jump,5),'visible',[Path(x).name for x in after[0]],'profile',[Path(x).name for x in persisted],'M3U unchanged',True,'plays',plays,'frequencies heard',dict(zip(freqs,heard)),flush=True)
        queue=[(1,str(originals[1])),(2,'jingle-sintonias.wav')]
        w._priority_queue=queue.copy();w._slot_music_key=None
        with patch.object(m.native_clock,'now',return_value=now):
            deck=e.player_principal
            assert deck.is_playing
            w._intro_on_music_started(deck, deck.current_track, deck._play_token)
        assert w._priority_queue==([queue[1]] if swap else queue), w._priority_queue
        print('QUEUE',a.scenario,[origin for origin,_ in w._priority_queue],flush=True)
    finally:
        encoder_manager.encoders=[]; e.shutdown()
