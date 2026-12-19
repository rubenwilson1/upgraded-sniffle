"""Actual player/mixer proof in a disposable profile, without devices or contacts."""
import datetime as dt
import json
import logging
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

scenario = sys.argv[1]
planner_paused = "--planner-paused" in sys.argv
assert scenario in ('fits', 'short', 'immediate', 'excluded', 'm3u')
with tempfile.TemporaryDirectory(prefix='srb-presenter-ad-', ignore_cleanup_errors=True) as tmp:
    root = Path(tmp)
    os.environ.update(LOCALAPPDATA=tmp, APPDATA=tmp, SRB_MAIN_DATA_DIR=tmp)
    sys.argv[:] = [sys.argv[0], '--profile', 'PresentadorPublicidadLab']
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager, '_init_speech', lambda _: None):
        import main_app as m
    import native_mixer
    import presentador
    from stream_encoder import encoder_manager
    sys.excepthook = sys.__excepthook__
    logging.getLogger('programme').addHandler(logging.StreamHandler())
    for name in ('_startup_services', '_start_configured_remote_server', '_start_remote_services', '_check_updates'):
        setattr(m.RadioAutomationMainWindow, name, lambda *_, **__: None)
    if sys.platform != 'win32':
        m.NativeBusQueue.open = classmethod(lambda cls, frames, cap: cls(native_mixer._lib, frames, cap))
    m.sd.query_devices = lambda *_, **__: []
    m.accessibility.speak_player = lambda *_, **__: None
    app = QApplication([])
    w = m.RadioAutomationMainWindow()
    e = w.audio_engine
    for timer in ('clock_timer', '_presenter_timer', '_tone_timer', '_ddns_timer',
                  'relay_title_timer', '_update_timer', '_duration_refresh_timer'):
        getattr(w, timer).stop()
    encoder_manager.stop_auto_connect()
    stamp = [dt.datetime(2026, 12, 14, 11, 59, 59)]
    m.native_clock.now = lambda: stamp[0]
    lock, chunks = threading.Lock(), []
    class Sink:
        _op_lock = threading.RLock()
        id, is_connected, processed, volume = 'fixture', True, True, 100
        auto_connect, send_metadata = False, False
        def send_audio(self, block, *args, **kwargs):
            with lock:
                chunks.append(block[:, 0].copy())
        def disconnect(self, *args, **kwargs):
            pass
    sink = Sink()
    encoder_manager.encoders = [sink]
    encoder_manager.send_audio = lambda wet, **kw: sink.send_audio(wet)
    try:
        fs = e.master_bus.sample_rate
        freqs = (300, 500, 600, 900, 1500, 1800, 2100, 2500, 2800)
        # A positive-fit fixture must leave time to build the bed on the
        # hosted runner, not just enough time to play the completed notice.
        # The short case keeps testing that preparation cannot delay an ad.
        song_len = {'short': .75, 'fits': 7.2}.get(scenario,4.2)
        paths = [root / n for n in ('music/song.wav', 'voice/notice.wav', 'beds/comment.wav', 'spot.wav',
                                     'close/ending.wav', 'hour/h12m01.wav', 'news.wav', 'return/back.wav', 'music/next.wav')]
        for path, freq, seconds in zip(paths, freqs, (song_len, .68, 2.3, .62, .41, .56, .6, .53, 2.0)):
            path.parent.mkdir(exist_ok=True)
            x = .24 * np.sin(2*np.pi*freq*np.arange(round(fs*seconds))/fs)
            sf.write(path, np.column_stack((x, x)), fs)
        music, notice, bed, spot, close, hour, news, back, next_song = paths
        w.list_tracks.clear()
        for path in (music, next_song):
            w.list_tracks.add_track_path(str(path))
        w.list_tracks.setCurrentRow(0)
        e.fade_settings['enabled'] = False
        e.time_fades['enabled'] = False
        e.time_announcement_enabled = scenario not in ('excluded', 'm3u')
        e.time_announcement_folder = str(hour.parent)
        e.time_announcement_format = 24
        e.automatic_time_minutes = [1]
        e.automatic_time_exclusions = []
        e.toks_settings['enabled'] = False
        e.informativo_events = []
        e.scheduled_events = []
        if planner_paused:
            w._toggle_scheduler_pause()
            assert e.scheduler_paused
        # '13:00' retains the normal notice (not the last-pass farewell).
        config = dict(spots=[dict(path=str(spot), kind='file', scheduled_slots=dict(days=[0], hours=[12, 13], minutes=[0]))],
                      times=[dict(name='Bloque', days='1', time='12:00:00', immediate=scenario=='immediate'),
                             dict(name='Más tarde', days='1', time='13:00:00')],
                      block=dict(duration_seconds=1, actions=[dict(after='closing', kind='DTMF', value='4')],
                                 jingles=[dict(anchor='after-tone', target='4', file=str(close))]),
                      fillers=[], general=[])
        if scenario == 'excluded':
            config['block']['exclusions'] = dict(hours=[12])
        data = Path(m.DATA_DIR)
        data.mkdir(parents=True, exist_ok=True)
        if scenario != 'm3u':
            (data / 'publicidad-borrador.json').write_text(json.dumps(config), encoding='utf-8')
        e.system_settings['publicidad_enabled'] = True
        rule = presentador.normalize_rule(dict(name='fixture', schedules=[dict(days=[0], start='08:00', end='20:00',
            profile=dict(pause_source='advertising', music_folders=[str(music.parent)], sections=dict(
                pause_call=dict(folders=[str(notice.parent)], backgrounds=[str(bed.parent)]),
                pause_return=dict(folders=[str(back.parent)], no_background=True))))]))
        e.presenter_settings['rules'] = [rule]
        def pump(seconds, clock=False):
            end = time.monotonic() + seconds
            next_clock = 0
            while time.monotonic() < end:
                app.processEvents()
                if clock and time.monotonic() > next_clock:
                    w._on_clock_tick()
                    next_clock = time.monotonic() + .1
                time.sleep(.005)
        pump(1.5)
        with lock:
            assert sum(map(len, chunks)) > fs//2, 'mixer did not start'
            chunks.clear()
        w._play_deck(1)
        pump(.15)
        assert e.player_principal.is_playing, (w.list_tracks.count(), w._playing_row, e.player_principal.current_track)
        stamp[0] = dt.datetime(2026, 12, 14, 12, 0, 0)
        if scenario == 'm3u':
            playlist = root/'nominal-advertising.m3u'
            playlist.write_text(str(spot)+'\n', encoding='utf-8')
            e.scheduled_events = [dict(name='Bloque', action='Reproducir Archivo de Audio...', param=str(playlist),
                                       kind='Normal', schedules=[dict(days=[0], time='12:00:00')])]
        w._on_clock_tick()
        if scenario not in ('m3u', 'excluded'):
            assert scenario == 'immediate' or (w._pending_scheduled_events and w._pending_scheduled_events[0].get('_publicidad')), (w._publicidad_config(), w._publicidad_fired, e.player_principal.current_track, getattr(w, '_publicidad_runtime', None))
        pump(song_len+.25 if scenario != 'immediate' else .4, clock=True)
        if scenario not in ('excluded', 'm3u'):
            assert w._publicidad_runtime.state and w._publicidad_runtime.state['spot_aired']
            e.informativo_events = [dict(name='News', action='Reproducir Archivo de Audio...', param=str(news),
                                    kind='Normal', schedules=[dict(time='12:01:00', days=[0])])]
            stamp[0] = dt.datetime(2026, 12, 14, 12, 1, 0)
            w._on_clock_tick()
        pump(4, clock=True)
        with lock:
            pcm = np.concatenate(chunks)
        step_ms = 10
        n = round(fs*step_ms/1000)
        sample_time = np.arange(n)/fs
        # Include the DTMF frequencies as nuisance terms in the fit.
        basis = np.array([fn(2*np.pi*f*sample_time) for f in (*freqs, 770, 1209) for fn in (np.sin, np.cos)]).T
        fit = pcm[:len(pcm)//n*n].reshape(-1,n)@np.linalg.pinv(basis).T
        bands = np.linalg.norm(fit.reshape(-1,len(freqs)+2,2),axis=2)
        indexes = []
        for i in range(len(freqs)):
            k = np.flatnonzero(bands[:,i]>(.018 if i==2 else .05 if i==0 else .075))
            parts = np.split(k, np.flatnonzero(np.diff(k)>2)+1)
            indexes.append(next((part for part in parts if len(part)>=4), np.array([], dtype=int)))
        print('PCM ranges (ms) song, notice, bed, ads, closing, hour, news, return, next:',
              [(int(k[0]*step_ms), int((k[-1]+1)*step_ms)) if len(k) else None for k in indexes], flush=True)
        if scenario == 'fits':
            assert len(indexes[1])*step_ms>=620 and len(indexes[2])*step_ms>=1750
            assert indexes[0][0] < indexes[1][0] < indexes[0][-1]
            assert indexes[2][-1]<=indexes[0][-1]+1 and indexes[2][-1]<indexes[3][0]
            assert indexes[0][-1]*step_ms>=song_len*1000-70
        else:
            assert not len(indexes[1]) and not len(indexes[2])
        if scenario in ('fits', 'short', 'immediate'):
            for i, expected in ((3,.62),(4,.41),(5,.56),(6,.6),(7,.53)):
                assert len(indexes[i])*step_ms>=expected*1000-55, (i, indexes[i])
            assert all(verified_disjoint_handoff(pcm, fs, freqs[i:i+2], indexes[i], indexes[i+1], n)
                       for i in (3,4,5,6,7))
            assert not w._pause_return_due
        else:
            assert not len(indexes[7]) and getattr(w, '_publicidad_runtime', None) is None
            assert bool(len(indexes[3])) == (scenario == 'm3u')
        print('PASS PCM Presentador por bloque:', scenario, flush=True)
        if planner_paused:
            print('PASS PCM pausa Planificador: locucion, Publicidad y retorno de Presentador',flush=True)
    finally:
        encoder_manager.encoders = []
        encoder_manager.stop_auto_connect()
        e.shutdown()
