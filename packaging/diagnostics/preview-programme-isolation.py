"""Use an isolated temporary profile, synthetic WAVs, and no network or audio devices."""
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading
import traceback
import time
from unittest.mock import patch

import numpy as np
import soundfile as sf
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication


def tone(path, seconds, hz, rate=44100):
    x = .45 * np.sin(2 * np.pi * hz * np.arange(round(seconds * rate)) / rate)
    sf.write(path, np.column_stack([x, x]), rate)


def frequency(pcm, rate=44100):
    x = np.concatenate(pcm)[:, 0]
    assert np.max(np.abs(x)) > .15
    return int(round(np.argmax(np.abs(np.fft.rfft(x))) * rate / len(x)))


def run(temp, check_processor=False):
    root = Path(temp)
    # main_app resolves a portable profile before loading the encoder and station config.
    os.environ['LOCALAPPDATA'] = temp
    os.environ['SRB_MAIN_DATA_DIR'] = temp
    sys.argv += ['--profile', 'IsolatedPreviewTest']
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager, '_init_speech', lambda self: None):
        import main_app as m
    sys.excepthook = sys.__excepthook__
    import player
    from stream_encoder import encoder_manager

    first, selected, playing, upcoming = [root / f'{name}.wav' for name in ('first', 'selected', 'playing', 'upcoming')]
    tone(first, .35, 313)
    tone(selected, .35, 677)
    tone(playing, 20, 419)
    tone(upcoming, .35, 1237)
    rotation = str(root / 'local.rot')
    chunks = []
    main_pcm = []
    devices = []
    stoppers = []
    lock = threading.Lock()

    class Sink:
        _op_lock = threading.RLock()
        id = 'preview-test'
        name = id
        is_connected = True
        processed = True
        volume = 100
        auto_connect = False
        send_metadata = False

        def send_audio(self, audio, *args, **kwargs):
            with lock:
                main_pcm.append(audio.copy())

        def disconnect(self, *args, **kwargs):
            pass

    class Output:
        def __init__(self, device, **options):
            devices.append(device)
            stoppers.append(threading.Event())
            self.closed = stoppers[-1]

        def start(self):
            pass

        def write(self, audio):
            chunks.append(audio.copy())
            time.sleep(len(audio)/44100)
            return False

        def stop(self):
            pass

        def abort(self):
            self.closed.set()

        def close(self):
            self.closed.set()

    def wait_for(test, what):
        for _ in range(300):
            if test():
                return
            a.processEvents()
            time.sleep(.01)
        raise AssertionError(what)

    a = QApplication([])
    with patch.object(m.RadioAutomationMainWindow, '_startup_services', lambda self: None), \
         patch.object(m.RadioAutomationMainWindow, '_start_remote_services', lambda self: None), \
         patch.object(m.RadioAutomationMainWindow, '_start_configured_remote_server', lambda self: None), \
         patch.object(m.RadioAutomationMainWindow, '_check_updates', lambda *args: None), \
         patch.object(m.RadioAutomationMainWindow, '_on_clock_tick', lambda self: None), \
         patch.object(m.accessibility, 'speak_player', lambda *args, **kwargs: None):
        w = m.RadioAutomationMainWindow()
        e = w.audio_engine
        e.scheduler_paused = True
        e.time_announcement_enabled = False
        m.audio_config.preview_device_id = 8
        m.audio_config.preview_enabled = True
        for name in ('principal', 'master2', 'monitor', 'monitor2'):
            setattr(m.audio_config, name + '_enabled', False)
        try:
            sink = Sink()
            encoder_manager.encoders = [sink]
            encoder_manager.send_audio = sink.send_audio
            e.player_principal.play_track(str(playing), -2, engine=e, send_to_broadcast=True)
            main_token = e.player_principal._play_token
            w.show()
            w.activateWindow()
            QTest.qWait(450)
            wait_for(lambda: any(np.max(np.abs(x)) > .15 for x in main_pcm), 'no signal on isolated programme mix')
            if check_processor:
                from PySide6.QtCore import QTimer
                from PySide6.QtWidgets import QTabWidget, QCheckBox
                observed = []
                def inspect_settings():
                    dialog = a.activeModalWidget()
                    if dialog is None:
                        QTimer.singleShot(100, inspect_settings)
                        return
                    tabs = dialog.findChildren(QTabWidget)
                    audio = next(t for t in tabs if any(t.tabText(i) == "Servicios de Radio Procesor" for i in range(t.count())))
                    audio.setCurrentIndex(next(i for i in range(audio.count()) if audio.tabText(i) == "Servicios de Radio Procesor"))
                    a.processEvents()
                    page = audio.currentWidget()
                    sub_tabs = [page.tabText(i) for i in range(page.count())]
                    assert sub_tabs == ['Procesor', 'AGC'], sub_tabs
                    toggle = next(c for c in dialog.findChildren(QCheckBox)
                                  if c.accessibleName() == "Aplicar Servicios de Radio Procesor a la preescucha independiente")
                    empty = not toggle.isChecked()
                    path = os.environ.get('SRB_PROCESSOR_CAPTURE')
                    screenshot_ok = not path or page.grab().save(path)
                    toggle.setFocus()
                    QTest.keyClick(toggle, Qt.Key_Space)
                    procesor_seen = (empty, toggle.isChecked(), screenshot_ok, page.accessibleName())
                    page.setCurrentIndex(1)  # subpestaña AGC
                    a.processEvents()
                    agc_toggle = next(c for c in dialog.findChildren(QCheckBox)
                                      if c.accessibleName() == "Aplicar AGC a la preescucha independiente")
                    agc_empty = not agc_toggle.isChecked()
                    agc_toggle.setFocus()
                    QTest.keyClick(agc_toggle, Qt.Key_Space)
                    observed.append((procesor_seen, agc_empty, agc_toggle.isChecked(), page.tabText(1)))
                    dialog.reject()
                QTimer.singleShot(150, inspect_settings)
                QTimer.singleShot(2000, lambda: a.activeModalWidget().reject() if a.activeModalWidget() else None)
                w._open_settings()
                assert observed == [((True, True, True, 'Servicios de Radio Procesor'), True, True, 'AGC')], observed
                assert w._processor_preview_enabled and w._agc_preview_enabled
                w.activateWindow(); a.setActiveWindow(w); a.processEvents()
                print('Procesor y AGC: pestaña propia en Audio, preescuchas independientes desmarcadas y activadas con Espacio', flush=True)

            with patch.object(player.native_audio_io, 'HAS_NATIVE', False), \
                 patch.object(player.sd, 'query_devices', lambda *args, **kwargs: {'default_samplerate': 44100, 'max_output_channels': 2}), \
                 patch.object(player, '_shared_audio_settings', lambda *args: None), \
                 patch.object(player.sd, 'OutputStream', Output), \
                 patch.object(player.NativeBlockingOutput, 'open', lambda *args: None):
                def test(widget, row, expected, name):
                    widget.setFocus()
                    widget.setCurrentRow(row)
                    a.processEvents()
                    assert w.isActiveWindow() and a.focusWidget() is widget
                    n = len(devices)
                    chunks.clear()
                    with lock:
                        start = len(main_pcm)
                    QTest.keyClick(widget, Qt.Key_P, Qt.ShiftModifier)
                    wait_for(lambda: len(stoppers) == n + 1 and stoppers[-1].is_set(), f'no preview for {name}')
                    wait_for(lambda: not e.player_preview.is_playing, 'preview did not complete')
                    wait_for(lambda: len(main_pcm) >= start + 12, 'insufficient programme PCM')
                    with lock:
                        programme = np.concatenate(main_pcm[start:])
                    assert abs(frequency(chunks) - expected) < 8, name
                    assert len(programme) >= 4410
                    assert abs(frequency([programme]) - 419) < 8, (name, frequency([programme]), len(programme))
                    y = programme[:, 0]
                    assert len(y) >= 4410, (name, len(y))
                    rms = [float(np.sqrt(np.mean(y[i:i+441]**2))) for i in range(0, len(y)-440, 441)]
                    assert min(rms) > .12, (name, min(rms))
                    spec = np.abs(np.fft.rfft(y))
                    bins = np.fft.rfftfreq(len(y), 1/44100)
                    bleed = np.max(spec[np.abs(bins - expected) < 12]) / np.max(spec)
                    assert bleed < .05, (name, bleed)
                    assert e.player_principal._play_token == main_token and e.player_principal.is_playing
                    assert devices[-1] == 8 and widget.currentRow() == row
                    print(f'{name}: preview {frequency(chunks)} Hz, programme {frequency([programme])} Hz, min programme RMS {min(rms):.3f}, relative bleed {bleed:.4f}, row {row}', flush=True)

                w.list_tracks.clear()
                for item in map(str, [first, selected]):
                    w.list_tracks.add_track_path(item)
                w._refresh_playlist_schedule()
                test(w.deck_principal_list, 1, 677, 'Principal')
                w._refresh_playlist_schedule()
                assert w.deck_principal_list.currentRow() == 1
                assert w.deck_sintonias_list.isHidden() and w.deck_sintonias_list.focusPolicy() == Qt.NoFocus
                widget = w.deck_auxiliar_list
                widget.set_tracks([(str(first), 'First'), (str(selected), 'Selected')])
                test(widget, 1, 677, 'Auxiliar')
                w.list_tracks.clear()
                # Cache a real media path; preview must consume neither rotation state nor programme.
                Path(rotation).touch()
                for item in (str(first), rotation):
                    w.list_tracks.add_track_path(item)
                w.list_tracks.item(1).setData(Qt.UserRole + 20, [rotation, str(upcoming)])
                w._playing_row = 1
                w._refresh_playlist_schedule()
                test(w.deck_principal_list, 1, 1237, 'Final .rot')
        finally:
            encoder_manager.encoders = []
            w._duration_stop.set()
            e.shutdown()
            w.hide()


if __name__ == '__main__':
    try:
        with TemporaryDirectory(prefix='srb-preview-regression-', ignore_cleanup_errors=True) as temp:
            run(temp, os.environ.get("SRB_CHECK_PROCESSOR_PREVIEW") == "1")
    except Exception:
        traceback.print_exc()
        sys.exit(1)
