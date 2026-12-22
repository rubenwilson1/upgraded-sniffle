"""Real-app check: un horario de Publicidad dispara su bloque como evento oculto:
cuña, relleno recortado con fundido a cero en el cierre y tono DTMF final por la
mezcla de emisión. Perfil aislado, sin red."""
from argparse import ArgumentParser
from pathlib import Path
import datetime as dt
import json
import logging
import os
import sys
import tempfile
import threading
import time
from unittest.mock import patch

import numpy as np
import soundfile as sf
from PySide6.QtCore import QTimer, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

p = ArgumentParser()
p.add_argument('scenario', choices=('bloque', 'desactivada', 'atajo', 'tono', 'duracion-sin-tono', 'duracion-primera-cuna', 'fundidos-archivo', 'jingles-tonos-prioridad', 'inmediato-vencido','fundidos-jingle-cuna','fundidos-cuna-jingle','fundidos-carpetas-rotacion','fundidos-encadenados','fundidos-encadenados-tarde'))
p.add_argument('--observe-missing-cross',action='store_true')
a = p.parse_args()
chain=a.scenario.startswith('fundidos-encadenados')
late=a.scenario.endswith('-tarde')
folders='fundidos-carpetas-rotacion'
individual=('fundidos-jingle-cuna','fundidos-cuna-jingle',folders)
with tempfile.TemporaryDirectory(prefix='srb-publicidad-') as tmp:
    root = Path(tmp)
    tempfile.tempdir = tmp
    os.environ.update(LOCALAPPDATA=tmp, APPDATA=tmp, SRB_MAIN_DATA_DIR=tmp)
    sys.argv[:] = [sys.argv[0], '--profile', 'PublicidadLab']
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager, '_init_speech', lambda self: None):
        import main_app as m
    sys.excepthook = sys.__excepthook__
    import native_mixer
    from stream_encoder import encoder_manager
    for k in ('_startup_services', '_start_configured_remote_server', '_start_remote_services', '_check_updates'):
        setattr(m.RadioAutomationMainWindow, k, lambda *_, **__: None)
    if sys.platform != 'win32':
        m.NativeBusQueue.open = classmethod(lambda cls, frames, cap: cls(native_mixer._lib, frames, cap))
    m.sd.query_devices = lambda *_, **__: []
    m.accessibility.speak_player = lambda *_, **__: None
    app = QApplication([]); w = m.RadioAutomationMainWindow(); e = w.audio_engine
    for timer in ('clock_timer', '_presenter_timer', '_tone_timer', '_ddns_timer',
                  'relay_title_timer', '_update_timer', '_duration_refresh_timer'):
        getattr(w, timer).stop()
    encoder_manager.stop_auto_connect()
    blocks = []
    lock = threading.Lock()
    class Sink:
        _op_lock = threading.RLock(); id = 'fixture'; is_connected = True; processed = True
        volume = 100; auto_connect = False; send_metadata = False
        def send_audio(self, block, *args, **kwargs):
            with lock:
                blocks.append(block[:, 0].copy())
        def disconnect(self, *args, **kwargs):
            pass
    sink = Sink(); encoder_manager.encoders = [sink]; encoder_manager.send_audio = lambda wet, **kw: sink.send_audio(wet)
    from publicidad_runtime import AdvertisingRuntime
    closes = []
    close_block = AdvertisingRuntime._close
    def observe_close(runtime, now):
        closes.append(runtime.clock() - runtime.state['actual_start'])
        return close_block(runtime, now)
    AdvertisingRuntime._close = observe_close
    try:
        fs = e.master_bus.sample_rate
        def tone(freq, seconds):
            t = np.arange(round(seconds * fs)) / fs
            x = .25 * np.sin(2 * np.pi * freq * t)
            x[:100] *= np.linspace(0, 1, 100); x[-100:] *= np.linspace(1, 0, 100)
            return np.column_stack((x, x))
        spot = root / 'cuna.wav'; sf.write(spot, tone(317, 1.8 if a.scenario == 'duracion-primera-cuna' else .5), fs)
        folder = root / 'relleno'; folder.mkdir()
        sf.write(folder / 'a.wav', tone(683, .8), fs)
        fake_now = dt.datetime(2026, 12, 16, 12, 0, 5)
        m.native_clock.now = lambda: fake_now
        config = {'spots': [dict(id='s1', kind='file', name='Spot', path=str(spot), priority=1,
                                 scheduled_slots=dict(days=list(range(7)), hours=[12], minutes=[0]),
                                 windows=[dict(days=list(range(7)), start='12:00', end='12:01')])],
                  'times': [dict(name='Bloque', days='1,2,3,4,5,6,7', time='12:00:00')],
                  'block': {'actions': [dict(kind='DTMF', value='45', after='closing', time='00:01')], 'jingles': []},
                  'fillers': [dict(name='R', folders=[str(folder)], windows=[])],
                  'general': []}
        if a.scenario in ('duracion-sin-tono', 'duracion-primera-cuna', 'fundidos-archivo'):
            config['block']['duration_seconds'] = 3 if a.scenario == 'fundidos-archivo' else 1
            if a.scenario in ('duracion-sin-tono', 'fundidos-archivo'):
                config['block']['actions'] = []
            else:
                config['block']['actions'][0].pop('time')
        if a.scenario == 'jingles-tonos-prioridad':
            assets = {}
            for name, hz in (('apertura', 211), ('segundo-inicio', 421), ('jingle-primera-posicion', 517),
                             ('cuna-cero', 591), ('jingle-entre-cunas', 683), ('jingle-cierre', 931)):
                f = root / (name + '.wav')
                sf.write(f, tone(hz, .27), fs)
                assets[name] = str(f)
            config['spots'].append(dict(config['spots'][0], id='s0', name='Spot cero',
                                        priority=0, path=assets['cuna-cero']))
            config['block'].update(opening=assets['apertura'], opening2=assets['segundo-inicio'],
                actions=[dict(kind='DTMF', value='1', after=1), dict(kind='DTMF', value='9', after='closing')],
                jingles=[dict(name=name, file=assets[name], anchor=anchor, target=target)
                         for name, anchor, target in [('jingle-primera-posicion', 'after-tone', '1'),
                                                      ('jingle-entre-cunas', 'before-position', 3),
                                                      ('jingle-cierre', 'after-tone', '9')]])
        if a.scenario == 'inmediato-vencido':
            config['times'][0]['immediate'] = True
            config['times'].append(dict(name='Sigue esperando', days='1,2,3,4,5,6,7', time='12:01:00',
                                        wait_minutes=2, immediate=False))
            config['spots'][0]['scheduled_slots']['minutes'] = [0,1]
            fake_now = fake_now.replace(hour=11, minute=59, second=59)
        if a.scenario in individual or chain:
            jfolder=root/'jingles';jfolder.mkdir()
            sf.write(spot,tone(317,.85),fs)
            jingle=jfolder/'jingle.wav';sf.write(jingle,tone(683,.85),fs)
            config['block'].update(jingles=[dict(name='Jingle',file=str(jingle),anchor='opening' if a.scenario!='fundidos-cuna-jingle' else 'after-last-spot')],actions=[])
            config['fillers']=[]
            if chain:
                ending=jfolder/'termina.wav'
                sf.write(ending,tone(931,.85),fs)
                final=jfolder/'despues-del-tono.wav'
                sf.write(final,tone(1091,.42),fs)
                config['block']['jingles'].extend([
                    dict(name='Último jingle',file=str(ending),anchor='after-last-spot'),
                    dict(name='Tras el tono',file=str(final),anchor='after-tone',target='9')])
                config['block']['actions']=[dict(kind='DTMF',value='9',after='closing',time='00:03')]
            spot_folder=root
            if a.scenario=='fundidos-carpetas-rotacion':
                # The December copy confirms the folder source type, not these
                # files or settings. These paths and all PCM are disposable.
                spot_folder=root/'cunas';spot_folder.mkdir()
                spot.rename(spot_folder/spot.name)
                config['spots'][0].update(kind='folder',path=str(spot_folder))
                config['block']['jingles'][0].pop('file')
                config['block']['jingles'][0]['folders']=[str(jfolder)]
        data = Path(m.DATA_DIR); data.mkdir(parents=True, exist_ok=True)
        (data / 'publicidad-borrador.json').write_text(json.dumps(config), encoding='utf-8')
        e.system_settings['publicidad_enabled'] = a.scenario != 'desactivada'
        e.fade_settings['enabled'] = False
        if a.scenario == 'fundidos-archivo':
            e.folder_fades = [dict(folder=str(root),recursive=False,enabled=True,type='Publicidad',curve='linear',
                                   overlap=0, **{'in':.12,'out':.15}),
                              dict(folder=str(folder),recursive=False,enabled=True,type='Publicidad',curve='linear',
                                   overlap=0, **{'in':.08,'out':.22})]
        calls=[]
        if a.scenario in individual or chain:
            first_jingle = a.scenario!='fundidos-cuna-jingle'
            e.fade_settings.update(enabled=True,overlap=.50,**{'in':.25,'out':.31})
            e.folder_fades=[dict(folder=str(jfolder),recursive=False,enabled=True,type='Indicativo',curve='linear',overlap=.26 if first_jingle else 0.,**{'in':.11,'out':.22}),
                dict(folder=str(spot_folder),recursive=False,enabled=True,type='Publicidad',curve='linear',overlap=.18 if chain else 0. if first_jingle else .18,**{'in':.19,'out':.33})]
            proof=root/'perfil-fundidos-propios.json'
            assert m.ConfigManager.save(e,playlist_items=[],path=str(proof))
            e.folder_fades=[];m.ConfigManager.load(e,path=str(proof))
            assert [r['overlap'] for r in e.folder_fades]==([.26,.18] if chain else [.26,0.] if first_jingle else [0.,.18])
            for deck in e.principal_decks:
                def trace(*args, original=deck.play_track, deck_number=deck.deck_num, **kw):
                    calls.append((Path(args[0]).name,deck_number,kw.get('fade_in',0),kw.get('fade_out',0),kw.get('overlap',0)))
                    return original(*args, **kw)
                deck.play_track=trace
        waits=[]
        if chain:
            # Hold only the retirement delivery (PCM continues). The live GUI
            # may also receive this event well after the producer requested a cross.
            finish=w._on_deck_track_finished
            tried=w._publicidad_try_cross
            decisions=[]
            def trace_cross(runtime,deck,token,**kwargs):
                accepted=tried(runtime,deck,token,**kwargs)
                if kwargs.get('retrying'):
                    decisions.append((accepted,round(deck._submitted_media,3)))
                return accepted
            w._publicidad_try_cross=trace_cross
            bridge=e.signal_bridge
            bridge.track_finished.disconnect(finish)
            def finish_on_gui(number,token):
                retiring=getattr(w,'_publicidad_retiring',None)
                if retiring is not None and (retiring[0].deck_num,retiring[1])==(number,token) and late and not waits:
                    waits.append((number,token))
                    QTimer.singleShot(210,lambda: finish(number,token))
                else:
                    finish(number,token)
            bridge.track_finished.connect(finish_on_gui,Qt.ConnectionType.QueuedConnection)
        # Do not start a timing assertion while the new Qt window and mixer are
        # still handling initial queued setup. This does not alter the ad timer.
        warm = time.monotonic() + 1.5
        while time.monotonic() < warm:
            app.processEvents(); time.sleep(.005)
        w._duration_refresh_timer.stop()
        with lock:
            assert sum(map(len, blocks)) >= fs//2, 'la mezcla no se estabilizó antes de la prueba'
            blocks.clear()
        if a.scenario == 'inmediato-vencido':
            w._publicidad_clock()  # The process was already observing at :59:59.
            protected = [True]
            w._protected_hourly_in_progress = lambda: protected[0]
            fake_now = fake_now.replace(hour=12, minute=0, second=0)
            w._on_clock_tick()
            assert any(ev.get('_publicidad') and ev.get('immediate') for ev in w._pending_scheduled_events)
            assert not getattr(w._publicidad_runtime, 'state', None)
            fake_now += dt.timedelta(seconds=1)
            protected[0] = False
            w._on_clock_tick()
            app.processEvents()
            assert not any(ev.get('_publicidad') for ev in w._pending_scheduled_events)
            assert w._take_explicit_publicidad() is None  # tones and shortcuts cannot recover it
            assert not getattr(w._publicidad_runtime, 'state', None)
            with lock:
                spent = np.concatenate(blocks) if blocks else np.zeros(1)
                assert np.max(np.abs(spent)) < .001
                blocks.clear()
            fake_now = fake_now.replace(minute=1, second=21)
        playlist_before = w.list_tracks.count()
        w._publicidad_clock()
        w._publicidad_clock()  # El horario solo se encola una vez por pase.
        if a.scenario == 'duracion-primera-cuna':
            deck = e.player_principal
            original_play = deck.play_track
            first_worker = threading.Event()
            requested = [False]
            def early_pcm_play(*args, **kwargs):
                if requested[0]:
                    return original_play(*args, **kwargs)
                requested[0] = True
                notify = kwargs['on_first_pcm']
                def signal_first(*event):
                    notify(*event)
                    first_worker.set()
                kwargs['on_first_pcm'] = signal_first
                original_play(*args, **kwargs)
                # Force the producer to signal before AdvertisingRuntime._play
                # can register the token. Qt queues it until the runtime is ready.
                assert first_worker.wait(2), 'no llegó el primer PCM de la cuña'
            deck.play_track = early_pcm_play
        queued = [ev for ev in w._pending_scheduled_events if ev.get('_publicidad')]
        if a.scenario == 'desactivada':
            assert not queued, 'con Publicidad desactivada no debe encolar'
            print('PUBLICIDAD desactivada: nada en cola, correcto', flush=True)
        else:
            assert len(queued) == 1, ('el horario no encoló el bloque', list(w._pending_scheduled_events))
            assert queued[0]['_publicidad_scheduled_at'] == fake_now.replace(second=0)
            assert w._pending_event_dispatch_blocker() is None, w._pending_event_dispatch_blocker()
            fake_now += dt.timedelta(minutes=1)  # Se respeta el pase previsto aunque arranque a las 12:01.
            pending_other = None
            if a.scenario in ('atajo', 'tono'):
                pending_other = dict(name='Informativo de prueba', _podcast_wait=True)
                w._pending_scheduled_events.appendleft(pending_other)
                if a.scenario == 'atajo':
                    w.show()
                    w.activateWindow()
                    app.processEvents()
                    w.list_tracks.setFocus()
                    QTest.keyClick(w.list_tracks, Qt.Key.Key_P, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier)
                    app.processEvents()
                else:
                    w._tone_messages.put(dict(kind='DTMF', code='45', action='Reproducir publicidad'))
                    w._poll_tone_actions()
            else:
                w._dispatch_pending_clock_event()
            runtime = w._publicidad_runtime
            assert runtime is not None and runtime.state is not None, 'el bloque no arrancó'
            until = time.monotonic() + 6.0
            final_pcm_deadline = None
            slowest_pump = 0.
            previous_pump = time.monotonic()
            while time.monotonic() < until:
                app.processEvents(); time.sleep(.005)
                pulse = time.monotonic()
                slowest_pump = max(slowest_pump, pulse - previous_pump)
                previous_pump = pulse
                if runtime.state is None:
                    final_pcm_deadline = final_pcm_deadline or time.monotonic() + .25
                    if time.monotonic() >= final_pcm_deadline:
                        break
            assert runtime.state is None, ('el bloque no terminó', runtime.state, runtime.current)
            assert w.list_tracks.count() == playlist_before, 'la playlist visible cambió'
            assert not [ev for ev in w._pending_scheduled_events if ev.get('_publicidad')], 'quedó un bloque pendiente'
            if pending_other is not None:
                assert any(ev is pending_other for ev in w._pending_scheduled_events), 'se consumió otro evento'
            with lock:
                pcm = np.concatenate(blocks) if blocks else np.zeros(1, dtype=np.float32)
            rate = fs
            n = round(rate * .02); t = np.arange(n) / rate
            freqs = (317, 683, 770, 1209, 852, 1336)
            basis = np.array([fn(2 * np.pi * freq * t) for freq in freqs for fn in (np.sin, np.cos)]).T
            coefficients = pcm[:len(pcm) // n * n].reshape(-1, n) @ np.linalg.pinv(basis).T
            amplitudes = np.linalg.norm(coefficients.reshape(-1, len(freqs), 2), axis=2).T
            spot_a, filler_a = amplitudes[:2]
            dtmf_a = np.max(amplitudes[2:], axis=0)
            spot_on = np.flatnonzero(spot_a > .07); dtmf_on = np.flatnonzero(dtmf_a > .07)
            if a.scenario == 'jingles-tonos-prioridad':
                # Distinct frequencies identify the audio actually captured by the broadcast bus.
                sequence_freqs = (211, 421, 697, 517, 591, 683, 317, 852, 931)
                basis = np.array([fn(2 * np.pi * hz * t) for hz in sequence_freqs
                                  for fn in (np.sin, np.cos)]).T
                fitted = pcm[:len(pcm) // n * n].reshape(-1, n) @ np.linalg.pinv(basis).T
                energy = np.linalg.norm(fitted.reshape(-1, len(sequence_freqs), 2), axis=2).T
                onsets = []
                for hz, values in zip(sequence_freqs, energy):
                    hits = np.flatnonzero(values > .065)
                    # Ignore an edge bin with spectral leakage; require successive driven bins.
                    runs = [run for run in np.split(hits, np.flatnonzero(np.diff(hits) != 1)+1) if len(run) >= 3]
                    assert len(runs) == 1, (hz, [r.tolist() for r in runs], float(max(values)))
                    onsets.append(int(runs[0][0]))
                assert all(b > a for a, b in zip(onsets, onsets[1:])), onsets
                assert len(closes) == 1 and closes[0] >= 1., closes
                print('PASS Publicidad: orden ascendente, jingles y tonos en posiciones y cierre natural', onsets, flush=True)
            elif chain:
                fs_chain=(683,317,931,852,1477,1091)
                basis=np.array([fn(2*np.pi*hz*t) for hz in fs_chain for fn in (np.sin,np.cos)]).T
                energy=np.linalg.norm((pcm[:len(pcm)//n*n].reshape(-1,n)@np.linalg.pinv(basis).T).reshape(-1,len(fs_chain),2),axis=2).T
                runs=[]
                for values in (*energy[:3],np.minimum(energy[3],energy[4]),energy[5]):
                    hits=np.flatnonzero(values>.038)
                    hits=[r for r in np.split(hits,np.flatnonzero(np.diff(hits)>2)+1) if len(r)>=3]
                    assert len(hits)==1 and len(hits[0])>=9,(calls, [len(r) for r in hits], [float(x.max()) for x in energy])
                    runs.append(hits[0])
                start=[int(r[0])*20 for r in runs]
                overlaps=[len(np.intersect1d(x,y))*20 for x,y in zip(runs,runs[1:])]
                print('PUBLICIDAD-CADENA',dict(late=late,waits=waits,retry=decisions,calls=calls,start_ms=start,overlap_ms=overlaps),flush=True)
                assert [(r[0],r[2],r[3],r[4]) for r in calls[:3]]==[('jingle.wav',.11,.22,.26),('cuna.wav',.19,.33,.18),('termina.wav',.11,.22,0.)],calls
                assert len(calls)==5 and calls[3][0].startswith('publicidad_') and calls[3][2:]==(0,0,0) and calls[4][0]=='despues-del-tono.wav' and calls[4][2:]==(.11,.22,0), calls
                assert start==sorted(set(start)) and 60<=overlaps[0]<=260 and overlaps[2:]==[0,0],(start,overlaps)
                if late:
                    assert waits and overlaps[1]==0 and calls[1][1]==calls[2][1],(waits,calls,overlaps)
                    assert len(decisions)==1 and not decisions[0][0] and decisions[0][1]>=.67, decisions
                else:
                    assert 60<=overlaps[1]<=180 and calls[0][1]==calls[2][1],(calls,overlaps)
                    assert not decisions or (len(decisions)==1 and decisions[0][0]), decisions
            elif a.scenario in individual:
                jh=np.flatnonzero(filler_a>.018); ch=np.flatnonzero(spot_a>.018)
                both=np.flatnonzero((filler_a>.035)&(spot_a>.035));
                print('FUNDIDOS-DISTINTOS',dict(calls=calls,both_ms=len(both)*20,
                    jingle_ms=[int(jh[0])*20,int(jh[-1]+1)*20],cuna_ms=[int(ch[0])*20,int(ch[-1]+1)*20]),flush=True)
                assert len(jh)>=27 and len(ch)>=27 and not len(dtmf_on)
                tracks=[('jingle.wav',.11,.22),('cuna.wav',.19,.33)]
                if not first_jingle: tracks.reverse()
                assert [(r[0],r[2],r[3]) for r in calls]==tracks,calls
                wanted=.26 if first_jingle else .18
                assert calls[1][-1]==0.,calls
                if a.observe_missing_cross:
                    assert calls[0][-1]==0 and not len(both),(calls,both)
                else:
                    assert calls[0][-1]==wanted and calls[0][1]!=calls[1][1] and 60<=len(both)*20<=wanted*1000,(calls,both)
                print('PASS Publicidad: rutas y fundidos personalizados distintos',flush=True)
            elif a.scenario == 'fundidos-archivo':
                peaks = []
                for values in (spot_a,filler_a):
                    hits = np.flatnonzero(values > .018)
                    runs = np.split(hits, np.flatnonzero(np.diff(hits) > 2)+1)
                    # Judge the first complete rendition of the file, not a
                    # repetition shortened by the timed closure.
                    first = runs[0]
                    peak = float(np.max(values[first])) if len(first) else 0.
                    assert len(first)>=10 and peak>.16, (len(first), peak, closes)
                    average_attack = float(np.mean(values[first[:2]])/peak)
                    average_release = float(np.mean(values[first[-2:]])/peak)
                    assert average_attack < .7 and average_release < .7, (average_attack,average_release)
                    peaks.append((round(average_attack,3),round(average_release,3)))
                assert not len(dtmf_on)
                print('PASS Publicidad: fundidos propios de cuña y relleno',peaks,flush=True)
            elif a.scenario == 'duracion-sin-tono':
                filler_on = np.flatnonzero(filler_a > .008)
                assert len(spot_on) and len(filler_on) and not len(dtmf_on)
                print('PUBLICIDAD sin tono: rangos cuña/relleno', [int(spot_on[0]), int(spot_on[-1])],
                      [int(filler_on[0]), int(filler_on[-1])], 'amplitud final', round(float(filler_a[filler_on[-1]]), 3), flush=True)
                # Measure the deadline on the clock that owns it, independently of
                # native output batching and the first amplitude threshold crossing.
                assert len(closes)==1 and 1.0 <= closes[0] < 1.13, closes
                assert filler_on[0] > spot_on[0] and 40 <= filler_on[-1] - spot_on[0] <= 57
                assert np.max(filler_a) > .09 and filler_a[filler_on[-1]] < .065
                print('PASS Publicidad: relleno y fundido sin acción de tono', flush=True)
            elif a.scenario == 'duracion-primera-cuna':
                assert len(dtmf_on), 'el cierre no ejecutó el tono'
                spot_tail = np.flatnonzero(spot_a[:dtmf_on[0]] > .015)
                print('PUBLICIDAD primer archivo largo: cuña', [int(x) for x in spot_tail[::max(1,len(spot_tail)-1)]],
                      'tono', [int(x) for x in dtmf_on[:3]], 'relleno máximo', round(float(np.max(filler_a)), 3), flush=True)
                assert len(spot_tail) and not np.any(filler_a > .08)
                gap = .02 * (dtmf_on[0] - spot_tail[0])
                # Independent proofs: the close command follows the first PCM
                # deadline; the mix contains a faded spot followed by the tone.
                assert len(closes)==1 and .995 <= closes[0] < 1.12, dict(close=closes, largest_qt_gap=round(slowest_pump,3))
                assert .87 < gap < 1.30, (gap, closes)
                assert np.max(spot_a) > .09 and np.max(spot_a[spot_tail[-1]-2:spot_tail[-1]+1]) < .095
                print('PASS Publicidad: primera cuña fundida antes del cierre', flush=True)
            else:
                assert len(spot_on) and len(dtmf_on), ('faltan la cuña o el tono', spot_on[:3], dtmf_on[:3])
                gap = .02 * (dtmf_on[0] - spot_on[0])
                filler_before_close = filler_a[max(0, dtmf_on[0] - 30):dtmf_on[0]]
                print('PUBLICIDAD spot->cierre', round(float(gap), 2), 's; relleno antes del cierre',
                      np.round(filler_before_close[::5], 3).tolist(), flush=True)
                assert .8 < gap < 1.6, ('el cierre no cayó a ~1 s del inicio real', gap)
                assert np.any(filler_before_close > .04), 'el relleno no sonó entre la cuña y el cierre'
                # The coarse window whose tone fit first exceeds the
                # threshold can be preceded by a window containing the rising
                # DTMF edge. Fit the known generated opening to mixed samples
                # so the last six filler estimates are entirely BEFORE it.
                closing = w._publicidad_tone_wav(dict(kind='DTMF',value='45'))
                reference, reference_rate = sf.read(closing,always_2d=True,dtype='float32')
                if reference_rate != rate:
                    reference = m.resample_stereo(reference,reference_rate,rate)
                reference = reference[:round(.08*rate),0]
                coarse = int(dtmf_on[0])*n
                low, high = max(0,coarse-3*n), min(len(pcm),coarse+3*n+len(reference))
                region = pcm[low:high]
                scores = np.correlate(region,reference,'valid')
                energy = np.r_[0.,np.cumsum(np.asarray(region,dtype=np.float64)**2)]
                denominator = np.sqrt(np.maximum(energy[len(reference):]-energy[:-len(reference)],1e-10)
                                      *float(reference@reference))
                scores /= denominator
                index = int(np.argmax(scores)); boundary = low+index
                assert scores[index]>.94 and boundary>=6*n,('no se pudo alinear el primer tono con el PCM',scores[index],boundary)
                before = pcm[boundary-6*n:boundary].reshape(6,n) @ np.linalg.pinv(basis).T
                tail = np.linalg.norm(before.reshape(-1,len(freqs),2)[:,1,:],axis=1)
                assert tail[-1] < max(tail[0], .01), ('el relleno no fundió a cero antes del cierre', tail)
                # Keep a separate negative check: the last filler cannot
                # carry into the first actual DTMF samples once aligned.
                after = pcm[boundary:boundary+len(reference)]
                residual = after-reference*(float(after@reference)/float(reference@reference))
                mixed = residual[:len(residual)//n*n].reshape(-1,n) @ np.linalg.pinv(basis).T
                leaking = np.linalg.norm(mixed.reshape(-1,len(freqs),2)[:,1,:],axis=1)
                assert np.max(leaking)<.018, ('quedó relleno durante el tono de cierre',leaking)
                print('PASS Publicidad bloque funcional, cierre alineado al PCM', int(boundary), round(float(scores[index]),5), flush=True)
        if a.scenario == 'inmediato-vencido':
            print('PASS Publicidad inmediato vencido: no sale tarde ni por tono; En espera conserva su pase',flush=True)
        print('PASS escenario', a.scenario, flush=True)
    finally:
        encoder_manager.encoders = []
        try:
            e.shutdown()
        finally:
            lg = logging.getLogger()
            for handler in tuple(lg.handlers):
                filename = getattr(handler, 'baseFilename', None)
                if filename and Path(filename).resolve().is_relative_to(root.resolve()):
                    lg.removeHandler(handler); handler.close()
