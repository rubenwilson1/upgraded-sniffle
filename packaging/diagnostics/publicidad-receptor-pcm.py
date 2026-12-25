"""Off-air receiver started by the Planner, then exact Publicidad dial."""
import argparse
import datetime as dt
import json
import logging
import os
from pathlib import Path
import queue
import sys
import tempfile
import threading
import time
from unittest.mock import patch

import numpy as np
import soundfile as sf
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

p = argparse.ArgumentParser()
p.add_argument('case', choices=('inmediato', 'retardado', 'sin-cunas', 'tarde',
                               'pips-mismo-segundo', 'pips-pase-posterior', 'pips-y-dos-pases',
                               'otro-receptor-25', 'otro-receptor-y-pase', 'receptor-por-tono-25',
                               'pips-superpuestos', 'pips-referencia', 'monitor-manual-25', 'bloque-secuencia-25', 'planificador-previo'))
p.add_argument('--follow-55', action='store_true', help='measure a second later pass without restarting the fixture')
p.add_argument('--capture-master', action='store_true')
p.add_argument('--single-copy-check', action='store_true', help='check steady monitor and encoder levels before the ad')
p.add_argument('--python-mixer', action='store_true', help='exercise the Python fallback without native composition')
p.add_argument('--programme-monitor-muted', action='store_true')
p.add_argument('--expect-monitor-mix', action='store_true')
p.add_argument('--monitor-on-master', action='store_true')
p.add_argument('--raw-encoder', action='store_true')
p.add_argument('--observe', action='store_true', help='report baseline even if a regression is present')
p.add_argument('--delete-before-25', action='store_true', help='remove the spent 18:55 event from the isolated Planner before 19:25')
p.add_argument('--witness-activation-first',action='store_true',help='test alternative tick order without modifying programme policy')
a = p.parse_args()
assert not a.single_copy_check or a.case == 'monitor-manual-25'
with_pips = a.case.startswith('pips-')
second_receiver = a.case.startswith('otro-receptor-')
receiver_recovery = a.case == 'otro-receptor-y-pase'
pips_overlay = a.case == 'pips-superpuestos'
pips_normal = with_pips and not pips_overlay
playlist_return = a.case == 'pips-referencia'
connection_tone = a.case == 'receptor-por-tono-25'
prior_planner_audio = a.case == 'planificador-previo'
second_pass = a.case == 'pips-y-dos-pases'
pips_collision = a.case in ('pips-mismo-segundo', 'pips-y-dos-pases')
with tempfile.TemporaryDirectory(prefix='srb-ad-receiver-',ignore_cleanup_errors=True) as tmp:
    root=Path(tmp)
    os.environ.update(LOCALAPPDATA=tmp,APPDATA=tmp,SRB_MAIN_DATA_DIR=tmp)
    sys.argv[:]=[sys.argv[0],'--profile','PublicidadReceptorLab']
    sys.path.insert(0, os.environ.get('SRB_TEST_SOURCE',str(Path(__file__).resolve().parents[2])))
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager,'_init_speech',lambda _:None):
        import main_app as m
    import native_mixer
    if a.python_mixer:
        m.NativeCycleDriver = m.NativeEngine = m.NativeRemoteMix = None
    from stream_encoder import encoder_manager
    sys.excepthook=sys.__excepthook__
    for key in ('_startup_services','_start_configured_remote_server','_start_remote_services','_check_updates'):
        setattr(m.RadioAutomationMainWindow,key,lambda *_,**__:None)
    if sys.platform!='win32':
        m.NativeBusQueue.open=classmethod(lambda cls,n,cap:cls(native_mixer._lib,n,cap))
    m.sd.query_devices=lambda *_,**__:[]
    physical=[];physical_lock=threading.Lock()
    if a.capture_master:
        audio_bus = next(cls for cls in vars(m).values() if isinstance(cls, type)
                         and '_native_cycle_setup' in cls.__dict__)
        def output_instead_of_device(self,name,pcm):
            if name == 'principal' and pcm is not None:
                with physical_lock: physical.append(pcm[:,0].copy())
        audio_bus._output=output_instead_of_device
    words=[];m.accessibility.speak_player=lambda text,*_,**__:words.append(text)
    app=QApplication([]); w=m.RadioAutomationMainWindow(); e=w.audio_engine
    for name in ('clock_timer','_presenter_timer','_tone_timer','_ddns_timer','relay_title_timer','_update_timer','_duration_refresh_timer'):
        getattr(w,name).stop()
    encoder_manager.stop_auto_connect()
    if a.capture_master:
        m.audio_config.principal_enabled=True
        m.audio_config.principal_device_id=-1
    e.time_announcement_enabled=False; e.toks_settings['enabled']=False; e.fade_settings['enabled']=False
    e.system_settings['publicidad_enabled']=True; e.informativo_events=[]
    m.native_clock.offset_us=lambda:0
    pips_at=dt.datetime(2026,12,23,18,59,55)
    at_25 = dt.datetime(2026,12,23,19,25,0)
    at_55 = dt.datetime(2026,12,23,18,55,0)
    second=at_55 if prior_planner_audio else pips_at if pips_collision or pips_overlay else at_25
    receive_at=(pips_at if with_pips else second)-dt.timedelta(seconds=2)
    if with_pips:
        e.toks_settings.update(enabled=True,half=False,hour=True,fade_stop=False,volume=20)
        if pips_overlay:
            e.toks_settings['exclusions']=[dict(dates=[pips_at.date().isoformat()],
                schedules=[[pips_at.hour,pips_at.minute]],mode='Reproducir en superposición')]
    clock=[receive_at-dt.timedelta(seconds=1)];m.native_clock.now=lambda:clock[0]
    router=e.master_bus.remote_audio; receiver=router.receivers[0]
    receiver.username='lab';receiver.token='lab';receiver.address='127.0.0.1:9'
    links=[]
    def start_receiver(index,*args,**kwargs):
        links.append(index); router.set_receiver_enabled(index,True); return object()
    e.remote_controller.start_receiver=start_receiver
    e.scheduled_events=[dict(name='Receptor planificado',action='Activar recepción remota',param='1',kind='Normal',
                             immediate=True,
                             schedules=[dict(days=[receive_at.weekday()],time=receive_at.time().isoformat())])]
    assert not a.witness_activation_first or a.case=='otro-receptor-25'
    assert not (a.delete_before_25 or a.follow_55) or prior_planner_audio
    if second_receiver:
        other=router.receivers[1]
        other.username='lab';other.token='lab';other.address='127.0.0.1:9'
        e.scheduled_events.append(dict(e.scheduled_events[0], name='Relevo a un segundo receptor', param='2',
                                       schedules=[dict(days=[at_25.weekday()],time=at_25.time().isoformat())]))
    if connection_tone:
        e.scheduled_events[0].update(connection_enabled=True,connection_code='7',connection_source='remote',connection_source_number=1,
                                     dtmf_enabled=True,dtmf_code='9',disconnect_source='remote',disconnect_source_number=1)
    bus=e.master_bus;fs=bus.sample_rate;frames=bus.block_size
    if connection_tone:
        bus.remote_tone_callbacks={}
    spot=root/'cuna.wav'; t=np.arange(round(.55*fs))/fs; wave=(.26*np.sin(2*np.pi*683*t)).astype(np.float32);sf.write(spot,np.repeat(wave[:,None],2,axis=1),fs)
    cfg=dict(spots=[dict(name='Cuña',path=str(spot),enabled=a.case!='sin-cunas',scheduled_slots=dict(days=[second.weekday()],hours=[second.hour],minutes=[second.minute]))],block=dict(actions=[]),times=[dict(name='Anuncio inmediato',days=str(second.weekday()+1),time=second.time().isoformat(),immediate=a.case!='retardado')])
    if prior_planner_audio:
        # Same path and order as the real 18:55 + 19:25 trace, with disposable
        # audio and receiver. Advance the fixture clock only between events.
        legacy=root/'archivo-planificador.wav'
        xx=np.arange(round(.64*fs))/fs
        wav=(.25*np.sin(2*np.pi*763*xx)).astype(np.float32)
        sf.write(legacy,np.repeat(wav[:,None],2,axis=1),fs)
        restore=dt.datetime(2026,12,23,19,1,18)
        e.scheduled_events.extend([
            dict(name='Archivo del Planificador',action='Reproducir Archivo de Audio...',param=str(legacy),kind='Normal',
                 immediate=True,schedules=[dict(days=[at_55.weekday()],time=at_55.time().isoformat())]),
            dict(e.scheduled_events[0], name='Receptor restaurado por el Planificador',
                 schedules=[dict(days=[restore.weekday()],time=restore.time().isoformat())]),
        ])
        cfg['times'].append(dict(cfg['times'][0], name='Publicidad independiente a las 19:25', time=at_25.time().isoformat()))
        cfg['spots'][0]['scheduled_slots']['hours']=[18,19]
        cfg['spots'][0]['scheduled_slots']['minutes']=[25,55]
        if a.follow_55:
            cfg['times'].append(dict(cfg['times'][-1], name='Publicidad independiente a las 19:55', time='19:55:00'))
    full_sequence=a.case=='bloque-secuencia-25'
    if full_sequence:
        clips={}
        for role, hz in (('cabecera',421),('desconexion',541),('vuelta',779)):
            xx=np.arange(round(.66*fs))/fs
            audio=(.23*np.sin(2*np.pi*hz*xx)).astype(np.float32)
            file=root/(role+'.wav');sf.write(file,np.repeat(audio[:,None],2,axis=1),fs)
            clips[role]=str(file)
        cfg['block'].update(opening=clips['cabecera'],
            actions=[dict(kind='MF',value='11',after=1),dict(kind='DTMF',value='9',after=1)],
            jingles=[dict(name='Desconexión',file=clips['desconexion'],anchor='before-tone',target='11'),
                     dict(name='Vuelta',file=clips['vuelta'],anchor='after-tone',target='9')])
        e.fade_settings.update(enabled=True,overlap=.35,**{'in':.2,'out':.35})
        e.folder_fades=[dict(folder=str(root),recursive=False,enabled=True,type='Publicidad',curve='linear',
                             overlap=.08,**{'in':.06,'out':.09})]
    if playlist_return:
        cfg['times'] = []
        music = root/'lista.wav'
        x = .23*np.sin(2*np.pi*683*np.arange(6*fs)/fs)
        sf.write(music,np.column_stack((x,x)),fs)
        w._playlist_replace([str(music)],None,w.deck_principal_list,announce=False)
    if receiver_recovery:
        cfg['times'].append(dict(cfg['times'][0], name='Pase tras el relevo', time='19:25:03'))
    if second_pass:
        cfg['times'].append(dict(cfg['times'][0], name='Pase posterior independiente', time=at_25.time().isoformat()))
        cfg['spots'][0]['scheduled_slots']['hours'] = [18, 19]
        cfg['spots'][0]['scheduled_slots']['minutes'] = [59, 25]
    (Path(m.DATA_DIR)/'publicidad-borrador.json').write_text(json.dumps(cfg),encoding='utf-8')
    heard=[];monitor=[];mon_queue=None;lock=threading.Lock();stop=threading.Event()
    if a.monitor_on_master:
        assert a.capture_master and a.case=='inmediato'
        receiver.monitor_destinations={'principal'}
        bus.remote_monitor_slots.add(0)
    if a.case=='monitor-manual-25':
        receiver.monitor_destinations={'monitor'}
        m.audio_config.monitor_enabled=True
        m.audio_config.monitor_device_id=-1
        if a.single_copy_check:
            m.audio_config.output_volumes["monitor"] = 60
        mon_queue=m.NativeBusQueue.open(frames,32)
        assert mon_queue is not None
        bus._physical_queues['monitor']=mon_queue
        # This exercises the selected manual monitor path, not a user profile.
        bus.remote_monitor_slots.add(0)
        if a.programme_monitor_muted:
            assert bus.toggle_temporary_output_mute('monitor')
    class Sink:
        _op_lock=threading.RLock();id='fixture';volume=100;processed=not a.raw_encoder;is_connected=True;auto_connect=False;send_metadata=False
        def send_audio(self,pcm,*_,**__):
            with lock: heard.append(pcm[:,0].copy())
        def disconnect(self,*_,**__): pass
    sink=Sink();encoder_manager.encoders=[sink];encoder_manager.send_audio=lambda wet,**kw:sink.send_audio(wet)
    def feed():
        pos=0; zero=time.monotonic()
        while not stop.is_set():
            x=(.25*np.sin(2*np.pi*317*(pos+np.arange(frames))/fs)).astype(np.float32)
            block=np.repeat(x[:,None],2,axis=1)
            if receiver.enabled: bus.submit_audio('remote:1',block,fs,dry=block)
            if second_receiver and other.enabled: bus.submit_audio('remote:2',block,fs,dry=block)
            pos+=frames;stop.wait(max(0,zero+pos/fs-time.monotonic()))
    worker=threading.Thread(target=feed,daemon=True);worker.start()
    def pump(seconds):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            app.processEvents();time.sleep(.004)
            if mon_queue is not None:
                while True:
                    try:
                        block=mon_queue.get_nowait()
                    except queue.Empty:
                        break
                    if block is not None:
                        monitor.append(block[:,0].copy())
    def ask_pending():
        before=len(words)
        QTest.keyClick(w, Qt.Key_P, Qt.ControlModifier | Qt.AltModifier)
        pump(.02)
        assert len(words)>before, 'Ctrl+Alt+P no se entregó a la ventana de pruebas'
        return words[-1]
    try:
        w.show();w.activateWindow()
        pump(.65);w._on_clock_tick();clock[0]=receive_at;w._on_clock_tick()
        if connection_tone:
            assert receiver.enabled and not receiver.automatic_active
            pcm=m.DTMFGenerator(fs).generate_tone('7',.45).astype(np.float32)
            feed_tone=bus.remote_tone_callbacks[0]
            for offset in range(0,len(pcm),frames):
                feed_tone(pcm[offset:offset+frames],fs)
            w._poll_tone_actions()
            assert (0,'disconnect',0) in w._remote_event_tones
        pump(.55)
        assert receiver.automatic_active and receiver.enabled and links==[0],(receiver,links)
        assert not w.relay_live
        if a.single_copy_check:
            assert (bus._ndriver is None) == a.python_mixer
            assert bool(monitor) and bool(heard)
            mon_peak = max(float(np.max(np.abs(x))) for x in monitor)
            air_peak = max(float(np.max(np.abs(x))) for x in heard)
            expected_monitor = .25 if a.programme_monitor_muted else .15
            assert abs(mon_peak - expected_monitor) < .02 and .23 < air_peak < .27, (mon_peak, air_peak)
            print('PASS retorno sin copia doble, monitor/encoder:', round(mon_peak,3), round(air_peak,3), flush=True)
        if full_sequence:
            real_block=w._publicidad_build_block(w._publicidad_config_data(), {'name':'Banco', '_publicidad_scheduled_at':at_25},at_25)
            print('Orden',[(kind,Path(path).name) for kind,path in real_block['sequence']],flush=True)
            w.publicidad_first_pcm.connect(lambda deck,token,at:print('Primer PCM',token,Path(deck.current_track).name,flush=True))
        runtime_states=[]; first_after_pips = None
        for step in range(44 if with_pips else 41 if full_sequence else 5):
            clock[0]=(pips_at if with_pips else second)+dt.timedelta(milliseconds=200*step+(1200 if a.case=='tarde' else 0))
            if a.witness_activation_first and step==0:
                assert w._clock_due_events() and other.enabled and other.automatic_active
            w._on_clock_tick(); pump(.19)
            runtime_states.append(bool(getattr(getattr(w,'_publicidad_runtime',None),'state',None)))
            if pips_collision and step == 33:
                first_after_pips = ask_pending()
        if second_receiver:
            first_after_pips=ask_pending()
            print('Consulta tras :25:00 con segundo receptor:',first_after_pips)
        if receiver_recovery:
            for offset_ms in range(2800,4400,200):
                clock[0]=at_25+dt.timedelta(milliseconds=offset_ms)
                w._on_clock_tick();pump(.19)
        boundary = None
        later_boundary = None
        if prior_planner_audio:
            with lock:
                boundary=len(heard)*frames
            assert not receiver.automatic_active and receiver.enabled
            clock[0]=restore;w._on_clock_tick();pump(.4)
            assert receiver.automatic_active and links==[0]
            if a.delete_before_25:
                clock[0]=at_25.replace(minute=16,second=58)
                planner=m.RadioScheduler(e,w);planner.show();planner.activateWindow();pump(.04)
                row=next(i for i in range(planner.list_events.count())
                         if planner.list_events.item(i).text()=='Archivo del Planificador')
                planner.list_events.setCurrentRow(row)
                QTest.keyClick(planner.list_events,Qt.Key_Delete)
                pump(.04);planner.close();w.activateWindow();pump(.04)
                assert not any(ev['name']=='Archivo del Planificador' for ev in e.scheduled_events)
                assert 'Evento eliminado' in words
                print('19:16:58: fila del Planificador eliminada y guardada',flush=True)
            for offset_ms in range(-200,1200,200):
                clock[0]=at_25+dt.timedelta(milliseconds=offset_ms)
                w._on_clock_tick();pump(.19)
            print('Ctrl+Alt+P tras 19:25:',ask_pending(),flush=True)
            if a.follow_55:
                with lock:
                    later_boundary=len(heard)*frames
                # Advance both the civil clock and the runtime's elapsed time
                # without touching any deck, receiver or configuration.
                runtime=w._publicidad_runtime
                startup_clock=runtime.clock
                runtime.clock=lambda:startup_clock()+1800
                clock[0]=at_25.replace(minute=54,second=59)
                w._publicidad_tick()
                print('19:54:59: bloque activo', bool(runtime.state),flush=True)
                follow=at_25.replace(minute=55)
                for offset_ms in range(-200,1200,200):
                    clock[0]=follow+dt.timedelta(milliseconds=offset_ms)
                    w._on_clock_tick();pump(.19)
                print('Ctrl+Alt+P tras 19:55:',ask_pending(),flush=True)

        if with_pips:
            if a.case=='pips-pase-posterior' or second_pass:
                for offset_ms in range(-200,1200,200):
                    clock[0]=at_25+dt.timedelta(milliseconds=offset_ms)
                    w._on_clock_tick();pump(.19)
                ask_pending()
            print('Consulta tras pips:', first_after_pips, '/ tras el 25:', words[-1])
            runtime=getattr(w,'_publicidad_runtime',None)
            if runtime is not None:
                deck=getattr(w,'_publicidad_playing_deck',None)
                print('Estado final',runtime.state,'en curso',runtime.current,'token real',getattr(deck,'_play_token',None))
        pump(.55)
        assert receiver.automatic_active is (not pips_normal) and receiver.enabled and links==([0,1] if second_receiver else [0]),(receiver,links)
        with lock:
            before_retake = sum(len(block) for block in heard)
        if playlist_return:
            # Only this new scheduled event, not elapsed time, restores audio.
            later = clock[0].replace(microsecond=0) + dt.timedelta(seconds=1)
            e.scheduled_events=[dict(name='Nueva recepción',action='Activar recepción remota',param='1',kind='Normal',
                                     immediate=True,schedules=[dict(days=[later.weekday()],time=later.time().isoformat())])]
            clock[0]=later; w._on_clock_tick(); pump(.5)
            assert receiver.automatic_active and receiver.enabled and links==[0]
            with lock:
                retaken = np.concatenate(heard)[before_retake:]
            assert len(retaken) >= .25 * fs
            window = retaken[-round(.2*fs):]
            t_retaken = np.arange(len(window))/fs
            assert 2*abs(np.mean(window*np.exp(2j*np.pi*317*t_retaken))) > .10, 'no volvió PCM con la nueva activación'
        if connection_tone:
            assert (0,'disconnect',0) in w._remote_event_tones
        with lock: pcm=np.concatenate(heard)[:before_retake]
        n=round(fs*.01); t=np.arange(n)/fs
        basis=np.array([f(2*np.pi*hz*t) for hz in (317,683,1000) for f in (np.sin,np.cos)]).T
        fit=pcm[:len(pcm)//n*n].reshape(-1,n)@np.linalg.pinv(basis).T
        raw,ad,pips=np.linalg.norm(fit.reshape(-1,3,2),axis=2).T
        ads=np.flatnonzero(ad>.075); remote=np.flatnonzero(raw>.08)
        inside=int(np.sum(raw[ads[3:-3]]>.08)) if len(ads)>6 else 0
        print('PCM PUBLICIDAD RECEPTOR: remoto=%d ms anuncio=%d ms ambos=%d ms retorno=%s latidos_con_bloque=%d receptor=%s' % (
            len(remote)*10,len(ads)*10,inside*10,bool(len(ads) and len(remote) and remote[-1]>ads[-1]+10),sum(runtime_states),receiver.automatic_active),flush=True)
        print('ruta PCM', 'bomba/C++' if bus._npumped_driver else 'driver/C++' if bus._ndriver is not None else 'bucle Python',flush=True)
        if a.capture_master:
            with physical_lock: out=np.concatenate(physical)
            master_fit=out[:len(out)//n*n].reshape(-1,n)@np.linalg.pinv(basis).T
            master_rx,master_ad,_=np.linalg.norm(master_fit.reshape(-1,3,2),axis=2).T
            master_ads=np.flatnonzero(master_ad>.075)
            master_rx_bins=np.flatnonzero(master_rx>.08)
            master_both=int(np.sum(master_rx[master_ads[3:-3]]>.08))
            print('PCM Máster 1: remoto=%d ms anuncio=%d ms simultáneos=%d ms; monitor en Máster=%s' % (
                len(master_rx_bins)*10,len(master_ads)*10,master_both*10,a.monitor_on_master),flush=True)
            if not a.observe:
                assert len(master_ads)>=43 and len(master_rx_bins)>=85
                assert master_rx_bins[0]<master_ads[0]-10 and master_rx_bins[-1]>master_ads[-1]+10
                assert master_both>=35 if a.monitor_on_master else master_both<=2
        if with_pips:
            # Ten-ms measurement bins straddle some attack/release edges.
            # Check each pulse and its spacing against the unchanged 5.5s
            # sequence, rather than summing the rounded bins from all edges.
            mask = np.flatnonzero(pips>.025)
            runs = [chunk for chunk in np.split(mask, np.where(np.diff(mask)>5)[0]+1) if len(chunk)]
            # A single partially filled bin can contain onset energy from
            # a non-pip source (the cue or remote).  No valid pip is that short.
            bursts = [chunk for chunk in runs if len(chunk) > 2]
            transient_bins = sum(len(chunk) for chunk in runs if len(chunk) <= 2)
            onsets = [int(chunk[0])*10 for chunk in bursts]
            widths = [int(chunk[-1]-chunk[0]+1)*10 for chunk in bursts]
            print('Pips:', list(zip(onsets,widths)), 'ms (inicio, duración); transitorios:',
                  transient_bins, 'tramas de 10 ms', flush=True)
            assert transient_bins <= 8, (transient_bins,onsets,widths)
            assert len(bursts)==6, (onsets,widths)
            assert all(80<=width<=120 for width in widths[:5]) and 470<=widths[-1]<=530, widths
            assert all(940<=gap<=1060 for gap in np.diff(onsets)), onsets
            assert 5430<=onsets[-1]+widths[-1]-onsets[0]<=5570, (onsets,widths)

        if prior_planner_audio:
            plan_basis=np.array([f(2*np.pi*763*t) for f in (np.sin,np.cos)]).T
            samples=pcm[:boundary]
            signal=np.linalg.norm(samples[:len(samples)//n*n].reshape(-1,n)@np.linalg.pinv(plan_basis).T,axis=1)
            original_ms=int(np.sum(signal>.09))*10
            stop_bin=(later_boundary+n-1)//n if later_boundary is not None else None
            second_ms=int(np.sum(ad[(boundary+n-1)//n:stop_bin]>.09))*10
            if stop_bin is not None:
                later_ms=int(np.sum(ad[stop_bin:]>.09))*10
                print('Publicidad 19:55:',later_ms,'ms',flush=True)
                if not a.observe:
                    assert later_ms>=430
            occupied=bool(getattr(getattr(w,'_publicidad_runtime',None),'state',None))
            print('Archivo Planificador 18:55:',original_ms,'ms; Publicidad 19:25:',second_ms,'ms; bloque activo:',occupied,flush=True)
            assert original_ms>=500
            if not a.observe:
                assert second_ms>=430 and not occupied
        if full_sequence:
            seq_freq=(317,421,683,541,11,852,779,1477)
            span=round(fs*.05);tt=np.arange(span)/fs
            mat=np.array([f(2*np.pi*hz*tt) for hz in seq_freq for f in (np.sin,np.cos)]).T
            fitted=pcm[:len(pcm)//span*span].reshape(-1,span)@np.linalg.pinv(mat).T
            amps=np.linalg.norm(fitted.reshape(-1,len(seq_freq),2),axis=2)
            first=[]
            for index in [1,2,3,4,5,6]:
                active=np.flatnonzero(amps[:,index]>.12)
                assert len(active)>=3,(seq_freq[index],len(active))
                first.append(int(active[0]))
            print('inicio cabecera/cuña/desconexión/MF/DTMF/vuelta (ms)',[i*50 for i in first],flush=True)
            assert first==sorted(set(first)) and first[4]-first[3]>=50
        if mon_queue is not None:
            out=np.concatenate(monitor)
            mon_fit=out[:len(out)//n*n].reshape(-1,n)@np.linalg.pinv(basis).T
            mon_rx,mon_ad,_=np.linalg.norm(mon_fit.reshape(-1,3,2),axis=2).T
            both=int(np.sum((mon_rx>.08) & (mon_ad>.075)))*10
            print('monitor manual simultáneo',both,'ms; encoder simultáneo',inside*10,'ms',flush=True)
            if a.programme_monitor_muted:
                assert np.sum(mon_ad>.075)<=2 and np.sum(mon_rx>.08)>=150
            elif a.expect_monitor_mix:
                assert both>=350
            else:
                mon_ads=np.flatnonzero(mon_ad>.075)
                mon_remote=np.flatnonzero(mon_rx>.08)
                assert len(mon_ads)>=43 and len(mon_remote)>=85
                assert both<=40 and mon_remote[0]<mon_ads[0]-10 and mon_remote[-1]>mon_ads[-1]+10
        if not a.observe:
            if pips_collision:
                assert not any(runtime_states), 'el pase que caduca nunca debe ocupar el runtime'
            if pips_collision or second_receiver:
                assert first_after_pips=='No hay publicidad pendiente',first_after_pips
            if pips_normal:
                assert len(remote) >= 25 and remote[-1] <= bursts[0][0] + 2
                if playlist_return:
                    assert len(ads) >= 150 and 0 <= ads[0] - bursts[-1][-1] <= 12
                    print('PASS reloj normal: seis pitidos, lista, sin retorno hasta nuevo evento; un enlace',flush=True)
                elif second_pass:
                    assert len(ads)>=43 and ads[0]>bursts[-1][-1] and inside<=2
                elif a.case=='pips-mismo-segundo':
                    assert not len(ads)
            elif a.case in ('retardado','sin-cunas','tarde') or (a.case=='otro-receptor-25' and not a.witness_activation_first):
                assert not len(ads) and len(remote)>110
            else:
                assert len(ads)>=43 and len(remote)>85 and inside<=2 and remote[0]<ads[0]-10 and remote[-1]>ads[-1]+10
    finally:
        stop.set();worker.join(2);encoder_manager.encoders=[];e.shutdown();logging.shutdown()
