"""Check actual selected item and isolated preview output, without opening an audio device."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch
import unittest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout
import main_app as m
from player import DeckListWidget


class PreviewSelection(unittest.TestCase):
    def setUp(self):
        self.qt = QApplication.instance() or QApplication([])
        self.window = QWidget()
        self.addCleanup(self.window.close)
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

    def check_preview(self, widget, row, expected):
        widget.setFocus()
        widget.setCurrentRow(row)
        self.qt.processEvents()
        self.assertIs(QApplication.focusWidget(), widget)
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
