"""Actual scheduler and mixed audio: Monday 00, advertising, news, Monday 30."""
import datetime as dt
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
from unittest.mock import patch

import numpy as np
import soundfile as sf
from PySide6.QtWidgets import QApplication
from pcm_handoff_fit import verified_disjoint_handoff
from pcm_reference_boundary import add_fixture_marker, capture_input_pcm, verified_decoded_cut

choose_next = "--next" in sys.argv
pause_show = "--pause" in sys.argv
sync_folder = "--sync" in sys.argv
planner_paused = "--planner-paused" in sys.argv
autonomous_clocks = "--autonomous-clocks" in sys.argv
dated_show = "--dated" in sys.argv
replay = "--replay-date" in sys.argv
live_delete = "--live-delete" in sys.argv
live_pending = "--live-pending" in sys.argv
live_once = "--live-once" in sys.argv
live_date = "--live-date" in sys.argv

with tempfile.TemporaryDirectory(prefix='srb-enlatados-pcm-',ignore_cleanup_errors=True) as tmp:
    root=Path(tmp)
    os.environ.update(LOCALAPPDATA=tmp,APPDATA=tmp,SRB_MAIN_DATA_DIR=tmp)
    sys.argv[:]=[sys.argv[0],'--profile','EnlatadosLab']
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager,'_init_speech',lambda _:None):
        import main_app as m
    import native_mixer
    from stream_encoder import encoder_manager
    sys.excepthook=sys.__excepthook__
    for key in ('_startup_services','_start_configured_remote_server','_start_remote_services','_check_updates'):
        setattr(m.RadioAutomationMainWindow,key,lambda *_:None)
    if sys.platform!='win32':
        m.NativeBusQueue.open=classmethod(lambda cls,frames,cap:cls(native_mixer._lib,frames,cap))
    m.sd.query_devices=lambda *_ ,**__:[]
    m.accessibility.speak_player=lambda *_ ,**__:None
    app=QApplication([]);w=m.RadioAutomationMainWindow();e=w.audio_engine
    for timer in ('clock_timer','_presenter_timer','_tone_timer','_ddns_timer','relay_title_timer','_update_timer','_duration_refresh_timer'):
        getattr(w,timer).stop()
    encoder_manager.stop_auto_connect()
    lock=threading.Lock(); audio=[]; marks=[]
    class Sink:
        id='fixture';is_connected=True;processed=True;volume=100;auto_connect=False;send_metadata=False
        _op_lock=threading.RLock()
        def send_audio(self,pcm,*a,**kw):
            with lock: audio.append(pcm[:,0].copy())
        def disconnect(self,*a,**kw): pass
    sink=Sink();encoder_manager.encoders=[sink];encoder_manager.send_audio=lambda wet,**kw:sink.send_audio(wet)
    fs=e.master_bus.sample_rate
    fake_now=[dt.datetime(2026,12,14,11,59,59)]
    m.native_clock.now=lambda:fake_now[0]
    try:
        show_dir=root/'episode';show_dir.mkdir()
        paths=[show_dir/'lunes 1.wav',root/'spot.wav',root/'news.wav',show_dir/'lunes 2.wav',show_dir/'jueves 1.wav']
        freqs=(300,600,900,1500,2200)
        lengths=(.51,.44,.56,.52,.48)
        for index,(path,f,duration) in enumerate(zip(paths,freqs,lengths)):
            wave=.25*np.sin(2*np.pi*f*np.arange(round(fs*duration))/fs)
            if live_pending or live_once or (choose_next and index in (0,4)):
                wave=add_fixture_marker(wave,fs,outgoing=index==0)
            sf.write(path,np.column_stack((wave,wave)),fs)
        traces=capture_input_pcm(e,paths,fs) if live_pending or live_once else None
        e.fade_settings['enabled']=False;e.time_fades['enabled']=False;e.time_announcement_enabled=False;e.toks_settings['enabled']=False
        w.list_tracks.clear()
        e.scheduled_events=[]
        e.informativo_events=[dict(name='Informativo', action='Reproducir Archivo de Audio...',kind='Normal',param=str(paths[2]),
                immediate=False,schedules=[dict(days=[0],time='12:30:00')])]
        e.system_settings['enlatados']=dict(programmes=[dict(name='H Show',id='hshow',source='folder',folder=str(show_dir),
            folder_mode='ordered',folder_order=[p.name for p in (paths[0],paths[3],paths[4])],immediate=False,wait_minutes=3,
            schedule_groups=[dict(weekdays=[1,4],hours='12',minutes='00,30',seconds='00')])],exclusions={})
        if choose_next:
            replacement = show_dir/'selección.wav'
            paths.append(replacement)
            freqs += (2520,)
            lengths += (.55,)
            extra = .25*np.sin(2*np.pi*freqs[-1]*np.arange(round(fs*lengths[-1]))/fs)
            extra = add_fixture_marker(add_fixture_marker(extra,fs,outgoing=False),fs,outgoing=True)
            sf.write(replacement,np.column_stack((extra,extra)),fs)
            next_traces = capture_input_pcm(e,(paths[0],paths[4],replacement),fs)
            e.informativo_events = []
            e.system_settings['enlatados']['programmes'][0]['schedule_groups']=[dict(weekdays=[1],hours='12',minutes='00,01,02',seconds='00')]
        cfg={'spots':[dict(path=str(paths[1]),kind='file',scheduled_slots=dict(days=[0],hours=[12],minutes=[15]))],
             'times':[dict(name='Publicidad entre bloques',days='1',time='12:15:00')],'block':{'actions':[]}}
        data=Path(m.DATA_DIR);data.mkdir(parents=True,exist_ok=True)
        (data/'publicidad-borrador.json').write_text(json.dumps(cfg),encoding='utf-8')
        def pump(seconds,clock=False):
            end=time.monotonic()+seconds; next_clock=0
            while time.monotonic()<end:
                app.processEvents()
                if clock and time.monotonic()>=next_clock:
                    w._on_clock_tick(); next_clock=time.monotonic()+.1
                time.sleep(.005)
        pump(1.5)
        with lock:
            assert sum(map(len,audio))>=fs//2
            audio.clear()
        if replay:
            from enlatados_ui import PassReplayDialog
            from PySide6.QtCore import QCoreApplication, QEvent, QTimer, Qt
            from PySide6.QtTest import QTest
            from PySide6.QtWidgets import QComboBox, QListWidget, QPushButton
            import shiboken6
            row = e.system_settings['enlatados']['programmes'][0]
            row['dated_schedule_groups'] = [dict(date='2026-12-14',hours=h,minutes='0',seconds='0',
                folder=str(show_dir)+os.sep+'.',folder_file=path.name)
                for h,path in zip(('12','13','14'),(paths[0],paths[3],paths[4]))]
            # Other programmes' exclusions cannot affect H Show. The first
            # two bindings have already passed; 14:00 is still in the future.
            other = dict(row,id='other',name='Otro',excluded_dates=['2026-12-14'])
            e.system_settings['enlatados']['programmes'].append(other)
            fake_now[0] = dt.datetime(2026,12,14,13,8)
            initial = json.dumps(e.system_settings['enlatados'],sort_keys=True)
            original_list = w._get_playlist_items()
            settings = m.AudioSettingsDialog(w)
            settings.setWindowModality(Qt.ApplicationModal)
            settings.tabs.setCurrentWidget(settings.locuciones_tabs)
            settings.locuciones_tabs.setCurrentWidget(settings.enlatados_panel)
            settings.show()
            app.processEvents()
            assert app.activeModalWidget() is settings
            panel = settings.enlatados_panel
            entry = next(b for b in panel.findChildren(QPushButton)
                         if b.text()=='Ejecutar un pase enlatado por fecha…')
            assert entry.isVisible() and entry.accessibleName()==entry.text() and not entry.autoDefault()
            if target := os.environ.get('SRB_ENLATADOS_LOCATION_SCREENSHOT'):
                assert settings.grab().save(target)
            panel.programmes[0]['name'] = 'Borrador sin guardar'
            panel._refresh()
            assert panel.listing.item(0).text().startswith('Borrador sin guardar')
            # Verify a Tab stop, rather than relying on direct focus alone.
            previous = next(b for b in panel.findChildren(QPushButton)
                            if b.text()=='Gestionar exclusiones…')
            previous.setFocus()
            QTest.keyClick(previous, Qt.Key_Tab)
            assert app.focusWidget() is entry
            opened, click_errors = [], []
            exec_replay = PassReplayDialog.exec
            def select_in_real_dialog(dialog):
                opened.append(dialog)
                def press():
                    try:
                        assert dialog.parentWidget() is panel and app.activeModalWidget() is dialog
                        assert dialog.findChild(QComboBox).currentText() == row['name']
                        listing = dialog.findChild(QListWidget)
                        assert listing.count()==2 and '13:00:00' in listing.item(0).text()
                        assert paths[3].name in listing.item(0).text() and paths[0].name in listing.item(1).text()
                        if len(opened)==1:
                            dialog.reject()
                        else:
                            if os.environ.get('SRB_ENLATADOS_REPLAY_SCREENSHOT'):
                                assert dialog.grab().save(os.environ['SRB_ENLATADOS_REPLAY_SCREENSHOT'])
                            run = next(b for b in dialog.findChildren(QPushButton) if b.text()=='Ejecutar este pase')
                            assert run.isEnabled(); run.click()
                    except Exception as err:
                        click_errors.append(err)
                        dialog.reject()
                QTimer.singleShot(25, press)
                return exec_replay(dialog)
            with patch.object(PassReplayDialog,'exec',select_in_real_dialog):
                with patch.object(w,'_run_elapsed_enlatado') as dispatch:
                    entry.setFocus(); QTest.keyClick(entry,Qt.Key_Space)
                    dispatch.assert_not_called()
                QCoreApplication.sendPostedEvents(None,QEvent.DeferredDelete)
                app.processEvents()
                assert len(opened)==1 and not shiboken6.isValid(opened[0])
                assert app.activeModalWidget() is settings
                entry.setFocus(); QTest.keyClick(entry,Qt.Key_Space)
            QCoreApplication.sendPostedEvents(None,QEvent.DeferredDelete)
            assert not click_errors, click_errors
            assert len(opened)==2 and not shiboken6.isValid(opened[1])
            assert app.activeModalWidget() is settings
            settings.reject()
            settings.deleteLater()
            QCoreApplication.sendPostedEvents(None,QEvent.DeferredDelete)
            pump(.95)
            assert initial==json.dumps(e.system_settings['enlatados'],sort_keys=True)
            assert w._get_playlist_items()==original_list
            with lock:
                pcm=np.concatenate(audio)
            n=round(fs*.01); t=np.arange(n)/fs
            basis=np.array([fn(2*np.pi*f*t) for f in freqs for fn in (np.sin,np.cos)]).T
            bands=np.linalg.norm((pcm[:len(pcm)//n*n].reshape(-1,n)@np.linalg.pinv(basis).T).reshape(-1,len(freqs),2),axis=2)
            durations=[int((bands[:,i]>.07).sum())*10 for i in range(len(freqs))]
            assert 490 <= durations[3] <= 550 and max(durations[i] for i in (0,1,2,4)) <= 10, durations
            print('PASS PCM Enlatados pase vencido: desde Enlatados por teclado; solo archivo de las 13; playlist y futuros horarios intactos',durations,flush=True)
            raise SystemExit(0)
        if autonomous_clocks:
            w._toggle_scheduler_pause()
            assert e.scheduler_paused
            e.toks_settings.update(enabled=True,half=True,hour=False,volume=100)
            e.informativo_events=[]
            e.system_settings['enlatados']={}
            fake_now[0]=dt.datetime(2026,12,14,12,29,54)
            w._on_clock_tick()
            fake_now[0]+=dt.timedelta(seconds=1)
            pump(6.5,clock=True)
            e.system_settings['promos']=dict(enabled=True,items=[dict(name='Promo',path=str(paths[3]))],
                schedules=[dict(name='Pase promo',days='1',time='12:30:05',quantity=1,immediate=False)])
            fake_now[0]=dt.datetime(2026,12,14,12,30,5)
            pump(1.2,clock=True)
            with lock:
                pcm=np.concatenate(audio)
            width=round(fs*.01); axis=np.arange(width)/fs
            basis=np.array([fn(2*np.pi*f*axis) for f in (1000,1500) for fn in (np.sin,np.cos)]).T
            fit=pcm[:len(pcm)//width*width].reshape(-1,width)@np.linalg.pinv(basis).T
            bands=np.linalg.norm(fit.reshape(-1,2,2),axis=2)
            first, second = [np.flatnonzero(bands[:,i]>.07) for i in (0,1)]
            assert len(first)>=30 and 46<=len(second)<=56 and first[-1]<second[0],(len(first),len(second))
            print('PASS PCM pausa Planificador: Tocks y Promos independientes',len(first),len(second),flush=True)
            raise SystemExit(0)
        if planner_paused:
            missed = dict(name='Solo Planificador',action='Reproducir Archivo de Audio...',param=str(paths[4]),
                          immediate=True,schedules=[dict(days=[0],time='12:15:00')])
            held = dict(missed, name='Pendiente ordinario', immediate=False, wait_minutes=1,
                        _queued_at=time.monotonic()-70)
            w._pending_scheduled_events.append(held)
            e.scheduled_events=[missed]
            w._toggle_scheduler_pause()
            assert e.scheduler_paused and not w._pending_scheduled_events
        w._on_clock_tick()
        if live_delete or live_pending or live_once or live_date:
            from enlatados_folder_state import snapshot
            monitor = w._enlatados_folder_monitor()
            clock = time.monotonic() + 60
            def observed(elapsed):
                monitor.observe(str(show_dir),snapshot(show_dir),clock+elapsed)
            observed(0)
            row = e.system_settings['enlatados']['programmes'][0]
            row['schedule_groups'] = [dict(weekdays=[1],hours='12',minutes='00,01,02',seconds='00')]
            order = row['folder_order'][:]
            e.informativo_events = []
            if live_date:
                row['dated_schedule_groups'] = [dict(date='2026-12-14',hours='12',minutes='0',seconds='0',
                    folder=str(show_dir),folder_file=paths[4].name)]
                paths[4].unlink()
                observed(1); observed(18)
                fake_now[0] = dt.datetime(2026,12,14,12,0)
                pump(.7,clock=True)
                fake_now[0] = dt.datetime(2026,12,21,12,0)
                pump(.9,clock=True)
                expected = (0,)
            else:
                fake_now[0] = dt.datetime(2026,12,14,12,0)
                pump(.15,clock=True)
                deck = e.player_principal
                assert deck.is_playing
                token = deck._play_token
                if live_delete:
                    pump(.6,clock=True)
                    paths[0].unlink()
                    observed(1)
                    assert monitor.ordered(str(show_dir),order)==order
                    observed(18)
                    assert monitor.ordered(str(show_dir),order)==order[1:]
                    fake_now[0] = dt.datetime(2026,12,21,12,0)
                    pump(.9,clock=True)
                    expected=(0,3)
                else:
                    if live_once:
                        row['next_folder_file'] = dict(folder=str(show_dir),file=paths[4].name,token='removed-once')
                    fake_now[0] = dt.datetime(2026,12,14,12,1)
                    w._on_clock_tick()
                    queued=[ev for ev in w._pending_scheduled_events if ev.get('_enlatado_show')]
                    assert len(queued)==1 and queued[0]['param']==str(paths[4 if live_once else 3]),queued
                    paths[4 if live_once else 3].unlink()
                    observed(1); observed(18)
                    assert deck.is_playing and deck._play_token==token
                    pump(1.2,clock=True)
                    if live_once:
                        assert w._enlatados_next_consumed()=={'hshow':'removed-once'}
                    expected=(0,3 if live_once else 4)
            with lock:
                pcm=np.concatenate(audio)
            width=round(fs*.01); axis=np.arange(width)/fs
            basis=np.array([fn(2*np.pi*f*axis) for f in freqs for fn in (np.sin,np.cos)]).T
            fit=pcm[:len(pcm)//width*width].reshape(-1,width)@np.linalg.pinv(basis).T
            bands=np.linalg.norm(fit.reshape(-1,len(freqs),2),axis=2)
            hits=[np.flatnonzero(bands[:,i]>.07) for i in range(len(freqs))]
            assert all(len(hits[i])==0 for i in range(len(freqs)) if i not in expected),[len(x) for x in hits]
            assert all(abs(len(hits[i])-lengths[i]*100)<=5 for i in expected),[len(x) for x in hits]
            bounds=[(int(hits[i][0]),int(hits[i][-1])) for i in expected]
            for i,j in zip(expected,expected[1:]):
                if traces is not None:
                    outgoing,incoming=[np.concatenate(traces[str(paths[k])]) for k in (i,j)]
                    result=verified_decoded_cut(pcm,fs,outgoing,incoming,(int(hits[i][-1])+1)*width,int(hits[j][0])*width)
                    assert len(outgoing)==round(lengths[i]*fs) and len(incoming)==round(lengths[j]*fs),result
                    assert 0<=result['gap_samples']<=round(.10*fs) and 'shared' not in result,result
                    print('PASS PCM Enlatados final íntegro:',result,flush=True)
                else:
                    assert verified_disjoint_handoff(pcm,fs,(freqs[i],freqs[j]),hits[i],hits[j],width),bounds
            assert row['folder_order']==order
            name=('live-delete' if live_delete else 'live-pending' if live_pending else 'live-once' if live_once else 'live-date')
            print(f'PASS PCM Enlatados {name}: {expected} {bounds}',flush=True)
            raise SystemExit(0)
        if dated_show:
            row = e.system_settings['enlatados']['programmes'][0]
            order = row['folder_order'][:]
            row['dated_schedule_groups'] = [dict(date='2026-12-14',hours='12',minutes='30',seconds='0',
                folder=str(show_dir),folder_file=paths[4].name)]
            e.informativo_events = []
            fake_now[0]=dt.datetime(2026,12,14,12,30)
            pump(1.0,clock=True)
            fake_now[0]=dt.datetime(2026,12,21,12,30)
            pump(1.0,clock=True)
            with lock:
                pcm=np.concatenate(audio)
            width=round(fs*.01); axis=np.arange(width)/fs
            basis=np.array([fn(2*np.pi*f*axis) for f in freqs for fn in (np.sin,np.cos)]).T
            fit=pcm[:len(pcm)//width*width].reshape(-1,width)@np.linalg.pinv(basis).T
            bands=np.linalg.norm(fit.reshape(-1,len(freqs),2),axis=2)
            hits = [np.flatnonzero(bands[:,i]>.07) for i in range(len(freqs))]
            assert all(not len(hits[i]) for i in (0,1,2))
            assert 42<=len(hits[4])<=52 and 46<=len(hits[3])<=56 and hits[4][-1]<hits[3][0], [len(x) for x in hits]
            assert row['folder_order']==order
            log_file = Path(m._log_handler.baseFilename)
            started = [line for line in log_file.read_text(encoding='utf-8').splitlines()
                       if 'evento H Show: primer audio sonando' in line]
            expected = ((paths[4],'2026-12-14T12:30:00'),(paths[3],'2026-12-21T12:30:00'))
            assert len(started)==2, started
            for line,(source,stamp) in zip(started,expected):
                assert f'archivo={str(source)!r}' in line and f'pase_enlatado={stamp}' in line,line
            print('PASS PCM Enlatados por fecha: solo el especial y la semana siguiente vuelve su horario',len(hits[4]),len(hits[3]),flush=True)
            raise SystemExit(0)
        if sync_folder:
            e.informativo_events = []
            fake_now[0]=dt.datetime(2026,12,14,12,0)
            pump(.85,clock=True)
            new_freq, new_duration = 2520, .52
            tmp_download = root/'sincronizado.wav'
            fresh = .23*np.sin(2*np.pi*new_freq*np.arange(round(fs*new_duration))/fs)
            sf.write(tmp_download,np.column_stack((fresh,fresh)),fs)
            tmp_download.replace(paths[3])  # same configured name, different contents
            fake_now[0]=dt.datetime(2026,12,14,12,30)
            pump(1.0,clock=True)
            with lock:
                pcm=np.concatenate(audio)
            width=round(fs*.01); axis=np.arange(width)/fs
            basis=np.array([fn(2*np.pi*f*axis) for f in (*freqs, new_freq) for fn in (np.sin,np.cos)]).T
            fit=pcm[:len(pcm)//width*width].reshape(-1,width)@np.linalg.pinv(basis).T
            bands=np.linalg.norm(fit.reshape(-1,len(freqs)+1,2),axis=2)
            counts=np.count_nonzero(bands>.07,axis=0)
            assert 45<=counts[0]<=55 and 47<=counts[-1]<=56 and not any(counts[1:-1]),counts
            print('PASS PCM Enlatados sincronizado: reproduce archivo nuevo con el mismo nombre, sin refresco manual',counts,flush=True)
            raise SystemExit(0)
        if pause_show:
            fake_now[0]=dt.datetime(2026,12,14,12,0)
            pump(.14,clock=True)
            deck = e.player_principal
            assert deck.is_playing
            token = deck._play_token
            show = e.system_settings['enlatados']['programmes'][0]
            waiting = w._enlatados_due([dt.datetime(2026,12,14,12,30)], fake_now[0])[0]
            w._pending_scheduled_events.append(waiting)
            e.system_settings['enlatados']['programmes'][0] = dict(show, enabled=False)
            w._discard_paused_enlatados()
            assert not w._pending_scheduled_events and deck.is_playing and deck._play_token == token
            assert not w._enlatado_still_eligible(waiting)
            assert not w._enlatados_due([dt.datetime(2026,12,14,12,30)],fake_now[0])
            pump(.75,clock=True)
            with lock:
                pcm=np.concatenate(audio)
            width=round(fs*.01); axis=np.arange(width)/fs
            basis=np.array([fn(2*np.pi*f*axis) for f in freqs for fn in (np.sin,np.cos)]).T
            fit=pcm[:len(pcm)//width*width].reshape(-1,width)@np.linalg.pinv(basis).T
            bands=np.linalg.norm(fit.reshape(-1,len(freqs),2),axis=2)
            counts=np.count_nonzero(bands>.07,axis=0)
            assert (lengths[0]-.05)*100<=counts[0]<=(lengths[0]+.04)*100 and not any(counts[1:]),counts
            e.system_settings['enlatados']['programmes'][0] = show
            relevant = w._enlatados_due([dt.datetime(2026,12,14,12,30)], fake_now[0])[0]
            assert relevant['param']==str(paths[3])
            print('PASS PCM Enlatados desactivado: sin cortar el bloque ni arrancar pases pendientes',counts,flush=True)
            raise SystemExit(0)
        if choose_next:
            fake_now[0]=dt.datetime(2026,12,14,12,0)
            pump(.16,clock=True)
            deck = e.player_principal
            assert deck.is_playing and deck._play_token == w._hidden_event_playback[1]
            current = deck._play_token
            show = e.system_settings['enlatados']['programmes'][0]
            order = show['folder_order'][:]
            # Save the correction while the first block is in progress. Mark the
            # program immediate for later occurrences to stress non-interruption.
            e.system_settings['enlatados']['programmes'][0] = dict(show, immediate=True,
                next_folder_file=dict(folder=str(show_dir),file=replacement.name,token='fixture-once'))
            fake_now[0]=dt.datetime(2026,12,14,12,1)
            w._on_clock_tick()
            assert deck.is_playing and deck._play_token==current
            queued = [ev for ev in w._pending_scheduled_events if ev.get('_enlatado_show')]
            assert len(queued)==1 and queued[0]['param']==str(replacement) and not queued[0]['immediate'], queued
            pump(1.15,clock=True)
            del w._enlatados_consumed
            assert w._enlatados_next_consumed()=={'hshow':'fixture-once'}
            fake_now[0]=dt.datetime(2026,12,14,12,2)
            pump(1.0,clock=True)
            with lock:
                pcm=np.concatenate(audio)
            width=round(fs*.01); axis=np.arange(width)/fs
            basis=np.array([fn(2*np.pi*f*axis) for f in freqs for fn in (np.sin,np.cos)]).T
            fit=pcm[:len(pcm)//width*width].reshape(-1,width)@np.linalg.pinv(basis).T
            bands=np.linalg.norm(fit.reshape(-1,len(freqs),2),axis=2)
            hit=[np.flatnonzero(bands[:,i]>.07) for i in range(len(freqs))]
            assert all(not len(hit[i]) for i in (1,2,3))
            bounds=[]
            for i in (0,5,4):
                assert (lengths[i]-.05)*100<=len(hit[i])<=(lengths[i]+.04)*100,(i,len(hit[i]))
                bounds.append((int(hit[i][0]),int(hit[i][-1])))
            outgoing,incoming=[np.concatenate(next_traces[str(paths[k])]) for k in (0,5)]
            result=verified_decoded_cut(pcm,fs,outgoing,incoming,(int(hit[0][-1])+1)*width,int(hit[5][0])*width)
            assert len(outgoing)==round(lengths[0]*fs) and len(incoming)==round(lengths[5]*fs),result
            assert 0<=result['gap_samples']<=round(.10*fs) and 'shared' not in result,result
            assert verified_disjoint_handoff(pcm,fs,(freqs[5],freqs[4]),hit[5],hit[4],width),bounds
            print('PASS PCM Enlatados próximo pase con final íntegro:',result,flush=True)
            assert e.system_settings['enlatados']['programmes'][0]['folder_order']==order
            print('PASS PCM Enlatados próximo pase: conserva bloque actual, una sola sustitución y vuelve al orden',bounds,flush=True)
            raise SystemExit(0)
        for minute in (0,15,30):
            fake_now[0]=dt.datetime(2026,12,14,12,minute)
            with lock:
                marks.append(sum(len(x) for x in audio))
            pump(1.7,clock=True)
        with lock:
            pcm=np.concatenate(audio)
        width=round(fs*.01); axis=np.arange(width)/fs
        basis=np.array([fn(2*np.pi*f*axis) for f in freqs for fn in (np.sin,np.cos)]).T
        fit=pcm[:len(pcm)//width*width].reshape(-1,width)@np.linalg.pinv(basis).T
        bands=np.linalg.norm(fit.reshape(-1,len(freqs),2),axis=2)
        bands_by_tone=[np.flatnonzero(bands[:,i]>.07) for i in range(len(freqs))]
        assert not len(bands_by_tone[-1]), 'un archivo distinto salió sin su propio pase'
        for i,(tone,length) in enumerate(zip(bands_by_tone[:4],lengths)):
            assert (length-.06)*100<=len(tone)<=(length+.04)*100,(i,len(tone))
        bounds=[(int(x[0]*width),int(x[-1]*width)) for x in bands_by_tone[:4]]
        # Verify the schedule boundary at real sample indices. A 10 ms fit
        # window can begin before the marker while containing audio only after
        # it, because the sink stores blocks whose size is not a multiple of
        # the fit window. Check the raw samples on the pre-boundary side too.
        for mark in marks[1:]:
            assert np.max(np.abs(pcm[mark-width:mark])) < .01,(marks,bounds,mark)
        for idx in range(3):
            end = marks[idx+1] if idx+1 < len(marks) else len(pcm)
            start = marks[idx]
            length = end-start
            phase = pcm[start:start+length//width*width].reshape(-1,width)@np.linalg.pinv(basis).T
            audible = np.linalg.norm(phase.reshape(-1,len(freqs),2),axis=2) > .07
            expected = [idx] if idx < 2 else [2,3]
            for tone in range(len(freqs)):
                count = np.count_nonzero(audible[:,tone])
                if tone in expected:
                    assert (lengths[tone]-.06)*100 <= count <= (lengths[tone]+.04)*100,(idx,tone,count,marks,bounds)
                else:
                    assert count==0,(idx,tone,count,marks,bounds)
        assert verified_disjoint_handoff(pcm,fs,freqs[2:4],bands_by_tone[2],bands_by_tone[3],width),bounds
        assert not w.list_tracks.count()
        if planner_paused:
            w._toggle_scheduler_pause()
            assert not e.scheduler_paused and not w._pending_scheduled_events
            print('PASS PCM pausa Planificador: Publicidad, Informativo y Enlatados siguen; evento propio no suena',flush=True)
        else:
            assert not e.scheduled_events
        print('PASS PCM enlatados: lunes 1, publicidad, informativo, lunes 2; nunca jueves 1:',bounds,flush=True)
    finally:
        encoder_manager.encoders=[];encoder_manager.stop_auto_connect();e.shutdown()
