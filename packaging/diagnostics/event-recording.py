"""Real-app check: an event with 'Iniciar grabación al ejecutar el evento' must record
for as long as the event plays and stop by itself when it ends. Isolated profile."""
from argparse import ArgumentParser
from pathlib import Path
import logging
import os
import sys
import tempfile
import threading
import time
import functools
import http.server
from unittest.mock import patch

import numpy as np
import soundfile as sf
from PySide6.QtWidgets import QApplication

p = ArgumentParser()
p.add_argument('scenario', choices=('normal', 'immediate', 'overlay', 'm3u', 'scheduled', 'during-music', 'relay', 'remote'))
p.add_argument('--no-record', action='store_true')
a = p.parse_args()
with tempfile.TemporaryDirectory(prefix='srb-event-rec-') as tmp:
    root = Path(tmp)
    tempfile.tempdir = tmp
    os.environ.update(LOCALAPPDATA=tmp, APPDATA=tmp, SRB_MAIN_DATA_DIR=tmp)
    sys.argv[:] = [sys.argv[0], '--profile', 'EventRecordingLab']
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
    m.accessibility.speak_player = lambda *_, **__: None
    app = QApplication([]); w = m.RadioAutomationMainWindow(); e = w.audio_engine
    for timer in ('clock_timer', '_presenter_timer', '_tone_timer'):
        getattr(w, timer).stop()
    encoder_manager.stop_auto_connect()
    server = None
    try:
        fs = e.master_bus.sample_rate
        duration = 3.0
        t = np.arange(round(duration * fs)) / fs
        x = .25 * np.sin(2 * np.pi * 523 * t)
        x[:100] *= np.linspace(0, 1, 100); x[-100:] *= np.linspace(1, 0, 100)
        song = root / 'evento.wav'; sf.write(song, np.column_stack((x, x)), fs)
        target = song
        if a.scenario == 'm3u':
            target = root / 'evento.m3u'; target.write_text('#EXTM3U\n' + str(song) + '\n', encoding='utf-8')
        rec = e.recorder
        rec.output_dir = str(root / 'grabaciones'); rec.format = 'WAV'
        server = None
        action, param = 'Reproducir Archivo de Audio...', str(target)
        if a.scenario == 'relay':
            handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(root))
            handler.log_message = lambda *args, **kwargs: None
            server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), handler)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            action, param = 'Iniciar retransmisión', f'http://127.0.0.1:{server.server_address[1]}/evento.wav'
        if a.scenario == 'remote':
            router = e.master_bus.remote_audio
            receiver = router.receivers[0]
            receiver.username = 'lab'; receiver.token = 'lab'; receiver.address = '127.0.0.1:9'
            def fake_start_receiver(index, host, port, token, on_state=None, **kwargs):
                router.set_receiver_enabled(index, True)
                return object()
            e.remote_controller.start_receiver = fake_start_receiver
            action, param = 'Activar recepción remota', '1'
        ev = {'name': 'Programa de recuerdos', 'action': action, 'param': param,
              'kind': 'Superpuesto' if a.scenario == 'overlay' else 'Normal', 'record_event': not a.no_record,
              'immediate': a.scenario == 'immediate', 'schedules': []}
        if a.scenario in ('normal', 'm3u', 'overlay', 'relay', 'immediate', 'remote'):
            ev['_manual_dispatch'] = True
        if a.scenario == 'during-music':
            other = root / 'cancion.wav'; sf.write(other, np.column_stack((x, x)), fs)
            w._playlist_replace([str(other)], None, w.deck_principal_list, announce=False)
            w.list_tracks.setCurrentRow(0); w.deck_principal_list.setCurrentRow(0); w._play_deck(1)
            for _ in range(60):
                app.processEvents(); time.sleep(.01)
            ev['_queue_dispatch'] = True
        if a.scenario == 'scheduled':
            ev['_queue_dispatch'] = True
        if a.scenario == 'immediate':
            w._execute_immediate_event(dict(ev))
        else:
            w._execute_scheduled_event(dict(ev))
        samples = []
        until = time.monotonic() + duration + 2.5
        remote_off = False
        while time.monotonic() < until:
            app.processEvents(); time.sleep(.01)
            if int(time.monotonic() * 10) % 2 == 0: w._check_event_recording()  # the real clock tick does this
            if a.scenario == 'remote' and not remote_off and time.monotonic() >= until - 2.5:
                w._set_automatic_remote(0, False); remote_off = True  # the reception ends after 3 s
            samples.append((round(time.monotonic() - (until - duration - 2.5), 2), bool(rec.is_recording)))
        early = [state for at, state in samples if 0.5 <= at <= 2.0]
        late = [state for at, state in samples if at >= duration + 1.5]
        files = sorted((root / 'grabaciones').glob('*.wav')) if (root / 'grabaciones').exists() else []
        frames = sf.info(str(files[-1])).frames if files else 0
        print('EVENT RECORDING', a.scenario, 'no_record', a.no_record, 'recording_during_event', all(early) and bool(early),
              'recording_after_event', any(late), 'files', [f.name for f in files], 'seconds_recorded', round(frames / fs, 2), flush=True)
        if a.no_record:
            assert not files and not any(s for _, s in samples), samples[:3]
        else:
            assert early and all(early), ('la grabación no siguió viva durante el evento', samples[::25])
            if a.scenario not in ('relay', 'overlay', 'during-music'):
                assert not any(late), ('la grabación no se paró al acabar el evento', samples[-5:])
            assert len(files) == 1 and frames > 1.5 * fs, (files, frames)
        print('PASS Event recording fixture', flush=True)
    finally:
        encoder_manager.encoders = []
        if server is not None:
            server.shutdown()
        try:
            e.shutdown()
        finally:
            lg = logging.getLogger()
            for handler in tuple(lg.handlers):
                filename = getattr(handler, 'baseFilename', None)
                if filename and Path(filename).resolve().is_relative_to(root.resolve()):
                    lg.removeHandler(handler); handler.close()
