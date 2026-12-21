"""Verifies the actual programme mix and the accessible settings on an isolated profile."""
from datetime import datetime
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
from PySide6.QtCore import Qt
from PySide6.QtGui import QAccessible
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialogButtonBox

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

with tempfile.TemporaryDirectory(prefix='srb-presenter-media-') as tmp:
    os.environ.update(LOCALAPPDATA=tmp, APPDATA=tmp, SRB_MAIN_DATA_DIR=tmp, QT_QPA_PLATFORM='offscreen')
    sys.argv[:] = [sys.argv[0], '--profile', 'PresenterMediaLaboratory']
    tempfile.tempdir = tmp
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager, '_init_speech', lambda self: None):
        import main_app as m
    sys.excepthook = sys.__excepthook__
    import native_mixer
    import presentador
    from presentador_ui import PresenterExclusionsDialog
    from stream_encoder import encoder_manager
    if sys.platform != 'win32':
        m.NativeBusQueue.open = classmethod(lambda cls, frames, cap: cls(native_mixer._lib, frames, cap))
    for k in ('_startup_services', '_start_configured_remote_server', '_start_remote_services', '_check_updates'):
        setattr(m.RadioAutomationMainWindow, k, lambda *_, **__: None)
    m.sd.query_devices = lambda *_, **__: []
    m.accessibility.speak_player = lambda *_, **__: None
    app = QApplication([])
    w = m.RadioAutomationMainWindow()
    e = w.audio_engine
    e.system_settings['playlist_autoplay'] = False
    for name in ('clock_timer', '_presenter_timer', '_tone_timer', '_ddns_timer', 'relay_title_timer', '_update_timer', '_duration_refresh_timer'):
        getattr(w, name).stop()
    encoder_manager.stop_auto_connect()
    blocks = []
    lock = threading.Lock()

    class Sink:
        _op_lock = threading.RLock()
        id = 'presenter-media-fixture'
        is_connected = True
        processed = True
        volume = 100
        auto_connect = False
        send_metadata = False

        def send_audio(self, data, *args, **kwargs):
            with lock:
                blocks.append(data[:, 0].copy())

        def disconnect(self, *args, **kwargs):
            pass

    sink = Sink()
    encoder_manager.encoders = [sink]
    encoder_manager.send_audio = lambda wet, **kwargs: sink.send_audio(wet)
    try:
        root = Path(tmp)
        now = datetime(2026, 12, 21, 12, 30)
        m.native_clock.now = lambda: now
        rule = presentador.new_rule('Voz de prueba')
        rule['schedules'] = [dict(presentador.ALL_DAY_SCHEDULE)]
        e.presenter_settings['rules'] = [rule]
        fs = e.master_bus.sample_rate
        freqs = (557, 853, 1619)

        def audio(name, freq, duration):
            x = .23 * np.sin(2 * np.pi * freq * np.arange(round(duration * fs)) / fs)
            path = root / f'{name}.wav'
            sf.write(path, np.column_stack((x, x)), fs)
            return str(path)

        jingle = audio('indicativo', freqs[0], .7)
        promo = audio('archivo-no-clasificado', freqs[1], .7)
        voice = audio('voz', freqs[2], 1.8)
        window_size = round(.01 * fs)
        t = np.arange(window_size) / fs
        basis = np.array([fn(2 * np.pi * f * t) for f in freqs for fn in (np.sin, np.cos)]).T
        analyse = np.linalg.pinv(basis).T

        def pump(seconds):
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline:
                app.processEvents()
                time.sleep(.003)

        def start_voice():
            turn = w._presenter_shift_owner(e.presenter_settings['rules'], now)
            w._presenter_pending = {'path': voice, 'turn': turn[2], 'level': 100, 'down_ms': 0, 'up_ms': 0}
            w._start_presenter_voice()

        def probe(kind, enabled, direction):
            e.stop_principal()
            e.player_sintonias.stop()
            e.master_bus.clear_source(e.player_sintonias.source_id)
            w._presenter_protected_decks.clear()
            e.presenter_settings['media_exclusions'] = {kind: enabled}
            pump(.16)
            with lock:
                blocks.clear()
            if direction == 'voice-first':
                start_voice()
                pump(.27)
            if kind == 'Indicativo':
                e.player_sintonias.play_track(jingle, -2, 100, engine=e, config=m.audio_config)
            else:
                w._execute_event_action({'action': 'Reproducir Archivo de Audio...', 'param': promo, 'kind': 'Normal',
                                         '_promo_tracks': (promo,), '_promo_sources': {}})
            if direction == 'track-first':
                pump(.20)
                start_voice()
            pump(1.08)
            with lock:
                pcm = np.concatenate(blocks)
            a = pcm[:len(pcm)//window_size*window_size].reshape(-1, window_size) @ analyse
            out = np.linalg.norm(a.reshape(-1, 3, 2), axis=2)
            program = out[:, 0 if kind == 'Indicativo' else 1] > .10
            simultaneous = int(np.count_nonzero(program & (out[:, 2] > .05)))
            assert np.count_nonzero(program) >= 59, (kind, direction, enabled, out.max(axis=0), int(program.sum()))
            if enabled:
                assert simultaneous == 0, (kind, direction, simultaneous)
                if direction == 'track-first':
                    assert out[:, 2].max() < .01, (kind, direction, out[:, 2].max())
                else:
                    assert out[:, 2].max() > .09, 'control: la voz debe sonar antes de que entre el jingle'
            else:
                assert simultaneous >= 25, (kind, direction, simultaneous)
            print('PCM', kind, 'protegido' if enabled else 'sin exclusión', direction, 'bloques simultáneos de 10 ms:', simultaneous, flush=True)

        for kind in ('Indicativo', 'Promo'):
            probe(kind, True, 'track-first')
            probe(kind, False, 'track-first')
        probe('Indicativo', True, 'voice-first')
        probe('Indicativo', False, 'voice-first')
        probe('Promo', True, 'voice-first')

        second = audio('otro-archivo-no-clasificado', freqs[1], .7)
        e.stop_principal()
        w._presenter_protected_decks.clear()
        e.presenter_settings['media_exclusions'] = {'Promo': True}
        e.system_settings['promos'] = {'enabled': True, 'items': [{'path': second, 'kind': 'file', 'enabled': True}]}
        w._execute_event_action({'action': 'Reproducir Archivo de Audio...', 'param': promo, 'kind': 'Normal',
                                 '_promo_tracks': (promo, second), '_promo_sources': {second: second}})
        deadline = time.monotonic() + 2.5
        while e.player_principal.current_track != second and time.monotonic() < deadline:
            pump(.012)
        assert e.player_principal.current_track == second
        assert w._presenter_media_excluded(), 'la segunda promo de la tanda también debe quedar protegida'
        start_voice()
        assert not e.player_intro.is_playing
        pump(.85)
        print('PCM tanda: segunda promo sin clasificar excluida por su procedencia', flush=True)

        # Go through the real manager save method, then load the actual profile again.
        dates = {'days': [4], 'dates': [], 'hours': []}
        e.presenter_settings['exclusions'] = dates.copy()
        e.presenter_settings.pop('media_exclusions', None)
        config = root / 'profile-verification.json'
        real_save = m.ConfigManager.save

        def check_and_close(dialog, accepted):
            assert isinstance(dialog, PresenterExclusionsDialog)
            for kind, label in presentador.MEDIA_EXCLUSIONS:
                assert dialog.media[kind].isChecked()
                assert QAccessible.queryAccessibleInterface(dialog.media[kind]).text(QAccessible.Text.Name) == label
            dialog.show()
            app.processEvents()
            screen = os.environ.get('SRB_PRESENTER_SCREENSHOT')
            if screen and accepted:
                assert dialog.grab().save(screen)
            dialog.media['Indicativo'].setFocus()
            QTest.keyClick(dialog.media['Indicativo'], Qt.Key_Tab)
            assert app.focusWidget() is dialog.media['Promo']
            QTest.keyClick(dialog.media['Promo'], Qt.Key_Space)
            assert dialog.media_value() == {'Indicativo': True, 'Promo': False}
            dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok if accepted else QDialogButtonBox.Cancel).click()
            return dialog.result()

        with patch.object(m.ConfigManager, 'save', side_effect=lambda engine, playlist_items: real_save(engine, playlist_items, str(config))) as calls:
            with patch.object(PresenterExclusionsDialog, 'exec', lambda dialog: check_and_close(dialog, False)):
                w._edit_presenter_exclusions(w)
                calls.assert_not_called()
                assert 'media_exclusions' not in e.presenter_settings
            with patch.object(PresenterExclusionsDialog, 'exec', lambda dialog: check_and_close(dialog, True)):
                w._edit_presenter_exclusions(w)
                calls.assert_called_once()
        e.presenter_settings.clear()
        m.ConfigManager.load(e, str(config))
        assert e.presenter_settings['media_exclusions'] == {'Indicativo': True, 'Promo': False}
        assert e.presenter_settings['exclusions'] == dates
        assert e.presenter_settings['rules'][0]['name'] == 'Voz de prueba'
        print('PRESENTER-MEDIA-PASS audio, dos casillas accesibles independientes, OK, Cancelar y perfil recargado', flush=True)
    finally:
        encoder_manager.encoders = []
        try:
            e.shutdown()
        finally:
            # A Windows FileHandler must close before deleting the temporary profile.
            logging.shutdown()
