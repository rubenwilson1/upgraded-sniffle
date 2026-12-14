"""Off-air source-level check. Parent process isolates profiles and checks real restarts."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import wave


def worker(mode):
    from unittest.mock import patch
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    import main_app as m
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import Qt
    from stream_encoder import encoder_manager

    def noop(*a, **k):
        pass

    def snapshot(w):
        return [w._get_playlist_items(), w.deck_principal_list.currentRow(), w._playlist_file]

    profile = Path(m.DATA_DIR)
    m.accessibility.speak_player = noop
    for name in ('_startup_services', '_start_configured_remote_server', '_start_remote_services', '_check_updates'):
        setattr(m.RadioAutomationMainWindow, name, noop)
    app = QApplication([])
    w = m.RadioAutomationMainWindow()
    for name in ('clock_timer', '_tone_timer', '_presenter_timer', '_ddns_timer'):
        getattr(w, name).stop()
    encoder_manager.stop_auto_connect()
    assert not encoder_manager.encoders
    original = ['first.wav', 'second.wav', 'first.wav', '[SILENCIO: 7]']
    source = str(profile / 'user-playlist.m3u')
    expected = [original, 2, source]
    if mode == 'inspect':
        actual = snapshot(w)
        assert actual == expected, (actual, expected)
        assert not w._hidden_event_active() and not getattr(w, '_event_m3u_remaining', ())
        assert w.close()
        return
    w._playlist_replace(original, source, w.deck_principal_list, announce=False)
    w.list_tracks.setCurrentRow(2)
    w.deck_principal_list.setCurrentRow(2)
    w.deck_principal_list.item(2).setData(Qt.UserRole + 1, True)
    w.deck_principal_list.item(2).setCheckState(Qt.Checked)
    tracks = ['event-first.wav', 'event-second.wav']
    for index, name in enumerate(tracks):
        with wave.open(str(profile / name), 'wb') as f:
            f.setnchannels(2); f.setsampwidth(2); f.setframerate(44100)
            f.writeframes(b'\x00\x00\x00\x00' * (22050 if index == 0 else 44100 * 12))
    m3u = profile / 'event-only.m3u'
    m3u.write_text('\n'.join(tracks)+'\n', encoding='utf-8')
    ev = dict(name='Disposable event', action='Reproducir Archivo de Audio...', kind='Normal',
              param=str(m3u), immediate=True, m3u_principal=False)
    w._execute_immediate_event(ev)
    assert w._hidden_event_active()
    before_finish = time.monotonic() + 8
    while Path(w.audio_engine.player_principal.current_track).name != tracks[-1]:
        if time.monotonic() >= before_finish:
            raise RuntimeError('Second M3U track did not start')
        app.processEvents()
        time.sleep(.01)
    assert w._hidden_event_active()
    assert snapshot(w) == expected, snapshot(w)
    if mode == 'update':
        installer = profile / 'placeholder-not-an-installer.exe'
        installer.touch()
        with patch.object(m.subprocess, 'Popen') as child, patch.object(m.shutil, 'copy2'), \
                patch.object(m, 'windows_update_script', return_value='no external command'), \
                patch.object(m.QMessageBox, 'warning', side_effect=RuntimeError('Update warning')):
            w._finish_update_download((str(installer), None))
            child.assert_called_once()
    else:
        assert w.close()
    primary = json.loads((profile / 'playlist_session.json').read_text(encoding='utf-8'))['decks'][0]
    config_rows = json.loads((profile / 'radio_config.json').read_text(encoding='utf-8'))['playlist']
    assert [primary['entries'], primary['row'], primary['path']] == expected, primary
    assert config_rows == original, config_rows


def main():
    if len(sys.argv) > 1 and sys.argv[1] == '--worker':
        worker(sys.argv[2])
        return
    for mode in ('close', 'update'):
        with tempfile.TemporaryDirectory(prefix='srb-playlist-check-') as root:
            env = dict(os.environ, LOCALAPPDATA=root, APPDATA=root, QT_QPA_PLATFORM='offscreen')
            script = str(Path(__file__).resolve())
            for worker_mode in (mode, 'inspect'):
                subprocess.run([sys.executable, '-u', script, '--worker', worker_mode,
                                '--profile', 'diagnostic'], env=env, check=True, timeout=22)
            print('PASS', mode, 'M3U unchecked, second track, actual close and new process; rows, duplicates, cursor and source preserved')


if __name__ == '__main__':
    main()
