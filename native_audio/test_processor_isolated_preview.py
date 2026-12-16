"""Private Procesor acceptance: no device, network, encoder or programme output."""
import json
import os
import threading
import wave
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch
import unittest

import numpy as np
import soundfile as sf

if os.name != 'nt':
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
import main_app as appmod
import native_mixer
import player
import processor_preview as ui
from processor_preview_engine import BlockProcessor, render


class IsolatedProcessor(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])
        cls.lib = native_mixer._lib
        if not getattr(cls.lib, 'srb_mb_create', None):
            raise unittest.SkipTest('Built without SRB_PROCESSOR_PREVIEW')

    def test_preview_option_and_settings_are_separate_from_the_profile(self):
        with TemporaryDirectory() as folder:
            store = Path(folder) / 'procesor-preescucha.json'
            profile = store.with_name('radio_config.json')
            profile.write_bytes(b'{"emission_fixture": true}')
            toggles = []
            dialog = ui.ProcessorDialog(store, self.lib, preview_enabled=False, on_preview_toggle=toggles.append)
            self.addCleanup(dialog.close)
            self.assertFalse(dialog.preview_toggle.isChecked())
            dialog.preview_toggle.click()
            self.assertEqual(toggles, [True])
            dialog.rows[0][1].setValue(4.5)
            dialog.save_button.click()
            other = ui.ProcessorDialog(store, self.lib, preview_enabled=False, on_preview_toggle=toggles.append)
            self.addCleanup(other.close)
            self.assertEqual(other.rows[0][1].value(), 4.5)
            self.assertFalse(other.preview_toggle.isChecked())
            self.assertEqual(profile.read_bytes(), b'{"emission_fixture": true}')

    def test_ceiling_saved_apart_and_main_schema_unchanged(self):
        with TemporaryDirectory() as folder:
            store = Path(folder) / 'procesor-preescucha.json'
            ceiling_store = Path(folder) / 'procesor-techo.json'
            dialog = ui.ProcessorDialog(store, self.lib, preview_enabled=False,
                                        on_preview_toggle=lambda v: None, ceiling_store=ceiling_store)
            self.addCleanup(dialog.close)
            self.assertEqual(dialog.ceiling.value(), -0.5)
            dialog.ceiling.setValue(-2.0)
            dialog.rows[-1][1].setValue(36.0)
            dialog.save_button.click()
            saved = json.loads(store.read_text())
            self.assertEqual(set(saved), {'bands', 'gain', 'protect'})  # la 503 sigue validándolo
            self.assertEqual(ui.read_settings(store)['gain'], 24)
            self.assertEqual(ui.read_output_settings(store, ceiling_store)['gain'], 36)
            self.assertEqual(ui.read_ceiling(ceiling_store), -2.0)
            saved['gain'] = 3
            store.write_text(json.dumps(saved))
            self.assertEqual(ui.read_output_settings(store, ceiling_store)['gain'], 3)

    def test_ceiling_helpers_validate_and_default(self):
        with TemporaryDirectory() as folder:
            store = Path(folder) / 'techo.json'
            self.assertEqual(ui.read_ceiling(store), -0.5)
            ui.write_ceiling(store, -3.0)
            self.assertEqual(ui.read_ceiling(store), -3.0)
            with self.assertRaises(ValueError):
                ui.write_ceiling(store, 0.5)
            store.write_text('{"ceiling_db": 5.0}')
            self.assertEqual(ui.read_ceiling(store), -0.5)

    def test_shared_native_processor_copies_audio_and_rejects_programme_routing(self):
        source = np.full((64, 2), .14, dtype=np.float32)
        control = BlockProcessor(self.lib, 48000, ui.PREVIEW_START)
        self.addCleanup(control.close)
        wet = control.process(source)
        self.assertFalse(np.shares_memory(source, wet))
        np.testing.assert_array_equal(source, np.full((64,2), .14, dtype=np.float32))
        self.assertFalse(np.array_equal(source, wet))
        deck = player.AudioPlayerDeck('fixture')
        with self.assertRaisesRegex(ValueError, 'preescucha independiente'):
            deck.play_track('never-opened.wav', 8, engine=object(), preview_processor=lambda rate: control)
        self.assertFalse(deck.is_playing)

    def test_wav_export_matches_same_native_blocks_preserving_original(self):
        with TemporaryDirectory() as folder:
            wave_in, wave_out = [Path(folder) / x for x in ('in.wav', 'out.wav')]
            sample = (.17 * np.sin(2*np.pi*813*np.arange(1637)/48000)*32767).astype('<i2')
            with wave.open(str(wave_in), 'wb') as f:
                f.setparams((1, 2, 48000, 0, 'NONE', 'not compressed')); f.writeframes(sample.tobytes())
            before = wave_in.read_bytes()
            self.assertEqual(render(self.lib, wave_in, wave_out, ui.PREVIEW_START), 0)
            control = BlockProcessor(self.lib, 48000, ui.PREVIEW_START)
            self.addCleanup(control.close)
            src = np.repeat(sample.astype(np.float32)[:,None]/32768,2,axis=1)
            expected = np.concatenate([control.process(src[:1024]), control.process(src[1024:])])
            with wave.open(str(wave_out), 'rb') as f:
                self.assertEqual((f.getnframes(),f.getnchannels()),(1637,2))
                pcm = f.readframes(1637)
            self.assertEqual(pcm, (expected.astype(np.float64)*32767).astype('<i2').tobytes())
            self.assertEqual(wave_in.read_bytes(), before)

    def test_real_selected_preview_player_changes_pcm_only_when_armed(self):
        from native_audio.test_preview_selection import PreviewSelection
        obj = PreviewSelection('test_regular_principal_uses_selected_nonfirst_row_without_moving_cursor')
        obj.setUp()
        self.addCleanup(obj.doCleanups)
        obj.principal_tracks(obj.files[:2])
        rate = 48000
        t = np.arange(rate//4)/rate
        pcm = .21*np.sin(2*np.pi*110*t)+.12*np.sin(2*np.pi*1637*t)
        sf.write(obj.files[1],np.column_stack((pcm,pcm)),rate)
        programme = Mock()
        obj.obj.audio_engine.master_bus = programme
        deck = player.AudioPlayerDeck('Preescucha prueba', deck_num=91)
        self.addCleanup(deck.stop)
        obj.obj.audio_engine.player_preview = deck
        obj.obj._processor_preview_library = lambda: self.lib
        obj.obj._processor_preview_store = lambda: Path(obj.files[1]).with_name('unused-settings.json')
        obj.obj._processor_ceiling_store = lambda: Path(obj.files[1]).with_name('unused-ceiling.json')
        master = True
        obj.obj._processor_master_enabled = lambda: master
        obj.focus_selection(obj.principal, 1)
        audio = []; done = threading.Event(); opened = []
        class LocalOnly:
            def __init__(self, device, **kwargs): opened.append(device)
            def start(self): pass
            def write(self, frames): audio.append(frames.copy()); return False
            def stop(self): pass
            def close(self): done.set()
        def play(enabled):
            obj.obj._processor_preview_enabled = enabled
            done.clear(); audio.clear()
            appmod.RadioAutomationMainWindow._toggle_playlist_preview(obj.obj)
            self.assertTrue(done.wait(4))
            with deck._stream_lock:
                pass
            for _ in range(150):
                if not deck.is_playing: break
                threading.Event().wait(.003)
            self.assertFalse(deck.is_playing)
            return np.concatenate(audio)
        with patch.object(player.native_audio_io,'HAS_NATIVE',False), \
                patch.object(player.sd,'query_devices',lambda *a,**kw: {'default_samplerate':rate,'max_output_channels':2}), \
                patch.object(player,'_shared_audio_settings',lambda *a: None), \
                patch.object(player.sd,'OutputStream',LocalOnly), \
                patch.object(player.NativeBlockingOutput,'open',lambda *a: None):
            dry, wet = play(False), play(True)
            master = False
            bypass = play(True)  # still armed, but master overrides the route
            master = True
            appmod.audio_config.output_volumes["preview"] = 32
            half_wet = play(True)
        self.assertEqual(opened,[8,8,8,8])
        np.testing.assert_allclose(bypass, dry, atol=2e-6)
        np.testing.assert_allclose(half_wet, wet * .5, atol=2e-6)
        self.assertEqual(dry.shape,wet.shape)
        self.assertGreater(float(np.max(np.abs(dry-wet))),.01)
        self.assertEqual(programme.mock_calls,[])
        self.assertTrue(obj.obj.audio_engine.player_principal.is_playing)


if __name__ == '__main__':
    unittest.main()
