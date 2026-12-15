"""Check actual selected item and isolated preview output, without opening an audio device."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch
import unittest
import os
import subprocess
import sys
import threading
import numpy as np
import soundfile as sf
import player
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout
import main_app as m
from player import DeckListWidget


class PreviewSelection(unittest.TestCase):
    def setUp(self):
        self.qt = QApplication.instance() or QApplication([])
        self.window = QWidget()
        self.addCleanup(self.close_fixture)
        layout = QVBoxLayout(self.window)
        self.principal, self.sint, self.aux = [DeckListWidget(label) for label in ('Principal', 'Sintonías', 'Auxiliar')]
        for widget in (self.principal, self.sint, self.aux):
            layout.addWidget(widget)
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.files = [str(Path(root.name, name)) for name in ('first.wav', 'selected.wav', 'reserved.wav')]
        for path in self.files:
            Path(path).touch()
        self.random = '[ALEATORIA]' + root.name
        self.preview = NS(is_playing=False, play_track=Mock())
        self.model = m.RadioPlaylistWidget()
        self.addCleanup(self.model.close)
        self.obj = NS(deck_principal_list=self.principal, deck_sintonias_list=self.sint,
                      deck_auxiliar_list=self.aux, list_tracks=self.model,
                      audio_engine=NS(player_preview=self.preview, player_principal=NS(is_playing=True)),
                      _playing_row=-1, _resolve_playable_path=lambda path: (path, False, ''),
                      _preload_playlist_item=Mock(return_value=self.files[2]))
        self.window.show()
        self.window.activateWindow()
        self.qt.processEvents()
        audio = NS(preview_device_id=8, preview_enabled=True, output_device=lambda name: -2,
                   output_volumes={'preview': 64})
        self._patch(m, 'audio_config', audio)
        self._patch(m.accessibility, 'speak_player', Mock())

    def _patch(self,target,name,new):
        ctx = patch.object(target,name,new); ctx.start(); self.addCleanup(ctx.stop)

    def principal_tracks(self, paths):
        self.principal.set_tracks([(p, str(i)) for i,p in enumerate(paths)])
        for p in paths:
            self.model.add_track_path(p)

    def close_fixture(self):
        self.window.close()
        self.qt.processEvents()

    def focus_selection(self, widget, row):
        # The full suite creates other top-level test windows. Request native
        # activation, then explicitly activate this fixture within Qt so a
        # background Windows runner cannot leave focus in another test window.
        self.window.activateWindow()
        self.qt.processEvents()
        self.qt.setActiveWindow(self.window)
        widget.setCurrentRow(row)
        widget.setFocus(Qt.OtherFocusReason)
        self.qt.processEvents()
        self.assertIs(self.qt.activeWindow(), self.window)
        self.assertIs(self.qt.focusWidget(), widget)

    def check_preview(self, widget, row, expected):
        self.focus_selection(widget, row)
        m.RadioAutomationMainWindow._toggle_playlist_preview(self.obj)
        self.preview.play_track.assert_called_once()
        args, kwargs = self.preview.play_track.call_args
        self.assertEqual(args, (expected, 8, 64))
        self.assertFalse(kwargs['send_to_broadcast'])
        self.assertIsNone(kwargs['engine'])
        self.assertFalse(kwargs['use_dsp'])
        self.assertEqual(widget.currentRow(), row)

    def test_regular_principal_uses_selected_nonfirst_row_without_moving_cursor(self):
        self.principal_tracks(self.files[:2])
        self.check_preview(self.principal, 1, self.files[1])

    def test_secondary_uses_its_selected_nonfirst_row_without_moving_cursor(self):
        self.sint.set_tracks([(p,p) for p in self.files[:2]])
        self.check_preview(self.sint, 1, self.files[1])

    def test_last_playing_random_does_not_preview_first_unrelated_track(self):
        self.principal_tracks([self.files[0], self.random])
        self.obj._playing_row = 1
        self.model.item(1).setData(Qt.UserRole + 20, [self.random, self.files[2]])
        self.check_preview(self.principal, 1, self.files[2])

    def test_playing_random_can_still_preview_following_row(self):
        self.principal_tracks([self.random, self.files[1]])
        self.obj._playing_row = 0
        self.check_preview(self.principal, 0, self.files[1])

    def test_preview_outputs_reserved_pcm_without_reaching_programme_bus(self):
        rate = 44100
        for path, hz in zip(self.files, (311, 677, 1237)):
            wave = .5*np.sin(2*np.pi*hz*np.arange(rate//4)/rate)
            sf.write(path, np.column_stack([wave,wave]), rate)
        self.principal_tracks([self.files[0], self.random])
        self.obj._playing_row = 1
        self.model.item(1).setData(Qt.UserRole + 20, [self.random, self.files[2]])
        pcm=[]; complete=threading.Event(); outputs=[]
        class Output:
            def __init__(self, device, **opts): outputs.append(device)
            def start(self): pass
            def write(self, audio): pcm.append(audio.copy()); return False
            def stop(self): pass
            def close(self): complete.set()
        real_deck=player.AudioPlayerDeck('Preescucha test', deck_num=91)
        self.addCleanup(real_deck.stop)
        self.obj.audio_engine.player_preview=real_deck
        programme=Mock()
        self.obj.audio_engine.master_bus=programme
        self._patch(player.native_audio_io, 'HAS_NATIVE', False)
        self._patch(player.sd, 'query_devices', lambda *a,**k: {'default_samplerate':rate,'max_output_channels':2})
        self._patch(player, '_shared_audio_settings', lambda *a: None)
        self._patch(player.sd, 'OutputStream', Output)
        self._patch(player.NativeBlockingOutput, 'open', lambda *a: None)
        self.focus_selection(self.principal, 1)
        m.RadioAutomationMainWindow._toggle_playlist_preview(self.obj)
        self.assertTrue(complete.wait(6), 'preview did not finish writing PCM')
        self.assertEqual(outputs,[8])
        self.assertEqual(self.principal.currentRow(),1)
        y=np.concatenate(pcm)[:,0]; spectrum=np.abs(np.fft.rfft(y))
        found=int(np.argmax(spectrum)*rate/len(y))
        self.assertLess(abs(found-1237),8)
        self.assertGreater(float(np.max(np.abs(y))),.2)
        self.assertEqual(programme.mock_calls,[])
        self.assertTrue(self.obj.audio_engine.player_principal.is_playing)


class PreviewProgrammeBoundary(unittest.TestCase):
    def test_actual_qt_shortcut_keeps_running_programme_mix_separate(self):
        script = Path(__file__).resolve().parents[1] / 'packaging' / 'diagnostics' / 'preview-programme-isolation.py'
        try:
            result = subprocess.run([sys.executable, '-u', str(script)], text=True, encoding='utf-8',
                                    capture_output=True, timeout=40, env={**os.environ, 'PYTHONUTF8':'1'})
        except subprocess.TimeoutExpired as exc:
            self.fail(f'Headless test did not finish: {exc.stdout!r}, {exc.stderr!r}')
        print(result.stdout, end='', flush=True)
        self.assertEqual(result.returncode, 0, result.stderr)
