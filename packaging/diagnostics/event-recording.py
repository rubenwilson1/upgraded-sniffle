"""Real-app check: an event with 'Iniciar grabación al ejecutar el evento' must record
for as long as the event plays and stop by itself when it ends. Isolated profile."""
from argparse import ArgumentParser
from pathlib import Path
import logging
import os
import sys
import tempfile
import time
from unittest.mock import patch

import numpy as np
import soundfile as sf
from PySide6.QtWidgets import QApplication

p = ArgumentParser()
p.add_argument('scenario', choices=('normal', 'immediate', 'overlay', 'm3u'))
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
        ev = {'name': 'Programa de recuerdos', 'action': 'Reproducir Archivo de Audio...', 'param': str(target),
              'kind': 'Superpuesto' if a.scenario == 'overlay' else 'Normal', 'record_event': not a.no_record,
              'immediate': a.scenario == 'immediate', 'schedules': [], '_manual_dispatch': True}
        log = logging.getLogger('programme')
        if a.scenario == 'immediate':
            w._execute_immediate_event(dict(ev))
        else:
            w._execute_scheduled_event(dict(ev))
        samples = []
        until = time.monotonic() + duration + 2.5
        while time.monotonic() < until:
            app.processEvents(); time.sleep(.01)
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
            assert not any(late), ('la grabación no se paró al acabar el evento', samples[-5:])
            assert len(files) == 1 and frames > 1.5 * fs, (files, frames)
        print('PASS Event recording fixture', flush=True)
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
