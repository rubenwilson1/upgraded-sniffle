"""PCMs from a disposable programme output and the actual planner/promo dispatch."""
import datetime as dt
import os
from pathlib import Path
import sys
import tempfile
import time
from unittest.mock import patch

import numpy as np
from PySide6.QtWidgets import QApplication
import soundfile as sf

case=sys.argv[1]
visible=case.endswith('-visible')
immediate=case.startswith('now-')
expires=case=='wait-expired'
twice=case=='wait-twice'
midnight=case=='now-midnight'
with tempfile.TemporaryDirectory(prefix='srb-promos-m3u-',ignore_cleanup_errors=True) as tmp:
    os.environ.update(LOCALAPPDATA=tmp,APPDATA=tmp,SRB_MAIN_DATA_DIR=tmp)
    sys.argv[:]=[sys.argv[0],'--profile','PromoPlannerLab']
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager,'_init_speech',lambda _:None):
        import main_app as m
    sys.excepthook=sys.__excepthook__
    import native_mixer
    import player
    from stream_encoder import encoder_manager
    from threading import RLock
    for method in ('_startup_services','_start_configured_remote_server','_start_remote_services','_check_updates'):
        setattr(m.RadioAutomationMainWindow,method,lambda *_,**__:None)
    if sys.platform!='win32':
        m.NativeBusQueue.open=classmethod(lambda cls,frames,cap:cls(native_mixer._lib,frames,cap))
    m.accessibility.speak_player=lambda *_,**__:None
    app=QApplication([])
    w=m.RadioAutomationMainWindow()
    e=w.audio_engine
    for timer in (w._presenter_timer,w._tone_timer,w.clock_timer):
        timer.stop()
    encoder_manager.stop_auto_connect()
    pcm=[]; calls=[]; original_samples=[]; resumed_samples=[]
    fs=e.master_bus.sample_rate
    tones={'uno':317,'dos':569,'tres':773,'promo-a':1091,'promo-b':1433}
    durations={'uno':3.8,'dos':1.65 if twice else .65,'tres':.70,'promo-a':1.2 if midnight else .30,'promo-b':.34}
    for name,f in tones.items():
        n=round(fs*durations[name]); t=np.arange(n)/fs
        other=.13*np.sin(2*np.pi*(211*t+19*t*t)) if name=='uno' else .08*np.sin(2*np.pi*f*t)
        sf.write(Path(tmp)/(name+'.wav'),np.column_stack((.20*np.sin(2*np.pi*f*t),other)),fs)
    playlist=Path(tmp)/'evento.m3u'
    playlist.write_text('#EXTM3U\nuno.wav\ndos.wav\ntres.wav\n',encoding='utf-8')
    class Sink:
        id='fixture'; _op_lock=RLock(); is_connected=True; processed=True; volume=100; auto_connect=False; send_metadata=False
        def send_audio(self,block,*args,**kw):
            pcm.append(block.copy())
        def disconnect(self,*args,**kw): pass
    encoder_manager.encoders=[Sink()]
    source_names={}
    old_play=player.AudioPlayerDeck.play_track
    def play(deck,path,*args,**opts):
        name=Path(path).stem
        first=len(calls)==0
        calls.append((name,opts.get('resume_at')))
        source_names[deck.source_id]=(name,opts.get('resume_at'),first)
        return old_play(deck,path,*args,**opts)
    old_submit=e.master_bus.submit_audio
    def submit(sid,chunk,*args,**kw):
        name,start,first=source_names.get(sid,(None,None,False))
        if name=='uno' and (first or start is not None):
            (original_samples if start is None else resumed_samples).append(chunk[:,1].copy())
        return old_submit(sid,chunk,*args,**kw)
    e.master_bus.submit_audio=submit
    e.time_announcement_enabled=False
    e.toks_settings['enabled']=False
    fades=(0. if immediate else .12) if case!='now-fade' else .18
    e.fade_settings.update(enabled=bool(fades),curve='linear',**{'in':0.,'out':fades,'overlap':fades},trim_silence=False)
    e.system_settings['publicidad_enabled']=False
    promo_start='23:59:59' if midnight else '13:00:01'
    e.system_settings['promos']=dict(enabled=True,items=[dict(name=name,path=str(Path(tmp)/(name+'.wav'))) for name in ('promo-a','promo-b')],
        schedules=[dict(name='Tanda de prueba',days='1',time=promo_start,quantity=2,immediate=immediate,
                        wait_seconds=1 if expires else 10)])
    if twice:
        e.system_settings['promos']['schedules'].append(dict(name='Segunda tanda',days='1',time='13:00:05',
                                                            quantity=2,immediate=False,wait_seconds=10))
    if midnight:
        e.system_settings['promos']['items'][1]['expires']='2026-12-14'
    wall=dt.datetime(2026,12,14,23,59,58) if midnight else dt.datetime(2026,12,14,13,0,0)
    started=time.monotonic()
    m.native_clock.now=lambda:wall+dt.timedelta(seconds=time.monotonic()-started)
    m.native_clock.offset_us=lambda:0
    try:
        with patch.object(player.AudioPlayerDeck,'play_track',play):
            w._execute_scheduled_event(dict(name='M3U del Planificador',action='Reproducir Archivo de Audio...',kind='Normal',
                                              param=str(playlist),m3u_principal=visible,_queued_at=time.monotonic()))
            while time.monotonic()-started<8.1:
                app.processEvents()
                w._on_clock_tick()
                if any(name=='tres' for name,_ in calls) and not e.player_principal.is_playing:
                    break
                time.sleep(.01)
        expected=['uno','dos','tres'] if expires else ['uno','promo-a','promo-b']+(['uno'] if immediate else [])+['dos','tres']
        if twice:
            expected=['uno','promo-a','promo-b','dos','promo-a','promo-b','tres']
        if midnight:
            expected=['uno','promo-a','uno','dos','tres']
        assert [name for name,_ in calls[:len(expected)]]==expected, (case,calls,expected)
        if expires:
            assert not any(name.startswith('promo-') for name,_ in calls)
        if immediate:
            offset=calls[2 if midnight else 3][1]
            assert .65<offset<2.0,(case,calls)
            resumed=np.concatenate(resumed_samples)
            reference=sf.read(Path(tmp)/'uno.wav',dtype='float32',always_2d=True)[0][:,1]
            k=round(offset*fs)
            np.testing.assert_allclose(resumed[:fs//10],reference[k:k+fs//10],atol=1e-6)
            assert len(resumed)+sum(map(len,original_samples))==len(reference),(case,k,len(resumed),sum(map(len,original_samples)),calls)
        if not immediate:
            assert sum(len(block) for block in original_samples)>=round(fs*3.8),(case,calls)
        # Confirm the intended tones actually reached the mixed output, in order.
        frames=np.concatenate(pcm)[:,0]
        n=round(fs*.01); t=np.arange(n)/fs
        basis=np.array([fn(2*np.pi*f*t) for f in tones.values() for fn in (np.sin,np.cos)]).T
        fitted=frames[:len(frames)//n*n].reshape(-1,n)@np.linalg.pinv(basis).T
        levels=np.linalg.norm(fitted.reshape(-1,len(tones),2),axis=2)
        edge=[]
        for name in dict.fromkeys(expected):
            active=np.flatnonzero(levels[:,list(tones).index(name)]>.08)
            assert len(active)>12,(case,name,active,calls)
            edge.append(active[0])
        assert edge==sorted(edge),(case,edge,calls)
        print(f'PASS promos en M3U {case}: {calls[:len(expected)]}',flush=True)
    finally:
        encoder_manager.encoders=[]
        e.shutdown()
