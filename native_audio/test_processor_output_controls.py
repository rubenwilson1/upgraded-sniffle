"""Per-output Procesor controls and chain wiring. Off-air only: no devices,
no network, no encoders. VST and Procesor are independent; Procesor goes
after VST when both are on (Ruben, 15 dic 2026, 23:32-23:33)."""
import ast
import json
import os
from pathlib import Path
import sys
import threading
from types import SimpleNamespace
from tempfile import TemporaryDirectory
import unittest

import numpy as np

if sys.platform != 'win32':
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtWidgets import QApplication, QCheckBox, QFormLayout, QLabel, QWidget

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import main_app as m
import stream_encoder
from native_cycle import NativeCycleDriver, KIND_PHYSICAL


class ControlsAndUpgrade(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_every_output_has_effect_checkboxes_and_defaults_off(self):
        for name in ('principal', 'master2', 'monitor', 'monitor2'):
            fx = m.audio_config.output_effects[name]
            self.assertIn('vst', fx)
            self.assertIn('procesor', fx)
            self.assertFalse(fx['procesor'])
            self.assertIn('agc', fx)
            self.assertFalse(fx['agc'])
        src = (ROOT / 'main_app.py').read_text(encoding='utf-8')
        tree = ast.parse(src)
        dlg = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'AudioSettingsDialog')
        init = next(n for n in dlg.body if isinstance(n, ast.FunctionDef) and n.name == '__init__')
        table = next(n for n in ast.walk(init) if isinstance(n, ast.Tuple)
                     and any(isinstance(t, ast.Tuple) and len(t.elts) == 2
                             and isinstance(t.elts[0], ast.Constant) and t.elts[0].value == 'procesor'
                             for t in n.elts))
        labels = [t.elts[1].value for t in table.elts]
        self.assertEqual(labels[-3:], ['VST', 'Servicios de Radio Procesor', 'AGC'])

    def test_upgrade_from_500_keeps_every_procesor_flag_off(self):
        # Saved config from 500 has no procesor keys anywhere.
        saved = {name: {"delay": False, "reverb": True, "vst": True} for name in m.audio_config.output_routes}
        for name in m.audio_config.output_routes:
            m.audio_config.output_effects[name].update(saved.get(name, {}))
            self.assertFalse(m.audio_config.output_effects[name]['procesor'])
            self.assertFalse(m.audio_config.output_effects[name]['agc'])
        enc = stream_encoder.Encoder.from_dict({"name": "Antena", "processed": True})
        self.assertFalse(enc.procesor)
        self.assertTrue(enc.processed)
        rec = SimpleNamespace()
        rec_old = {"processed": True, "use_vst": True}
        engine = SimpleNamespace(recorder=rec)
        src = (ROOT / 'main_app.py').read_text(encoding='utf-8')
        tree = ast.parse(src)
        cm = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'ConfigManager')
        load = next(n for n in cm.body if isinstance(n, ast.FunctionDef) and n.name == 'load')
        lines = src.splitlines()
        node = next(n for n in load.body if lines[n.lineno - 1].strip().startswith('audio_engine.recorder.use_procesor = '))
        exec(compile(ast.Module(body=[node], type_ignores=[]), 'load', 'exec'), dict(audio_engine=engine, rec=rec_old))
        self.assertFalse(rec.use_procesor)
        src2 = (ROOT / 'main_app.py').read_text(encoding='utf-8')
        self.assertIn('remote_server_use_procesor = _procesor_aplica(', src2)

    def test_recording_procesor_checkbox_is_separate_and_persists(self):
        src = (ROOT / 'main_app.py').read_text(encoding='utf-8')
        lines = src.splitlines()
        tree = ast.parse(src)
        dlg = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'AudioSettingsDialog')
        init = next(n for n in dlg.body if isinstance(n, ast.FunctionDef) and n.name == '__init__')
        first = next(i for i, n in enumerate(init.body) if lines[n.lineno - 1].strip().startswith('self.chk_rec_procesor = QCheckBox('))
        end = next(i for i, n in enumerate(init.body[first:], first) if lines[n.lineno - 1].strip().startswith('self.chk_rec_procesor.toggled.connect('))
        make = compile(ast.Module(body=init.body[first:end + 1], type_ignores=[]), 'dlg', 'exec')
        save = next(n for n in dlg.body if isinstance(n, ast.FunctionDef) and n.name == 'save_settings')
        flag = next(n for n in save.body if lines[n.lineno - 1].strip().startswith('audio_engine.recorder.use_procesor = '))
        pane = QWidget(); form = QFormLayout(pane)
        rec = SimpleNamespace(use_procesor=False, use_vst=False)
        chk_vst = QCheckBox("Grabar con VST")
        ns = dict(self=SimpleNamespace(chk_rec_vst=chk_vst), l_rec=form, rec=rec, QCheckBox=QCheckBox, QLabel=QLabel)
        exec(make, ns)
        chk = ns['self'].chk_rec_procesor
        self.assertEqual(chk.text(), "Grabar con Servicios de Radio Procesor")
        self.assertFalse(chk.isChecked())
        chk.setChecked(True)
        self.assertFalse(ns['self'].chk_rec_vst.isChecked())
        ns['self'].chk_rec_vst.setChecked(True)
        self.assertFalse(chk.isChecked())
        ns['self'].chk_rec_vst.setChecked(False)
        self.assertIn('Servicios de Radio Procesor', chk.accessibleDescription())
        for value in (True, False):
            chk.setChecked(value)
            exec(compile(ast.Module(body=[flag], type_ignores=[]), 'save', 'exec'),
                 dict(audio_engine=SimpleNamespace(recorder=rec), self=ns['self']))
            self.assertEqual(rec.use_procesor, value)
        pane.close()

    def test_encoder_dialog_has_two_distinct_checkboxes(self):
        src = (ROOT / 'stream_encoder.py').read_text(encoding='utf-8')
        self.assertIn('"Activar Servicios de Radio Procesor en este encoder"', src)
        enc = stream_encoder.Encoder(name="Antena", procesor=True)
        self.assertTrue(stream_encoder.Encoder.from_dict(enc.to_dict()).procesor)
        self.assertFalse(stream_encoder.Encoder.from_dict(enc.to_dict() | {"procesor": False}).procesor)

    def test_encoder_and_recording_agc_save_separately_and_old_profiles_default_off(self):
        old = stream_encoder.Encoder.from_dict({"name": "Antena", "processed": False})
        self.assertFalse(old.agc)
        old.agc = True
        restored = stream_encoder.Encoder.from_dict(old.to_dict())
        self.assertTrue(restored.agc)
        self.assertFalse(restored.processed)
        self.assertFalse(restored.procesor)
        src = (ROOT / 'main_app.py').read_text(encoding='utf-8')
        tree = ast.parse(src)
        cm = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'ConfigManager')
        load = next(n for n in cm.body if isinstance(n, ast.FunctionDef) and n.name == 'load')
        setting = next(n for n in load.body if ast.unparse(n).startswith('audio_engine.recorder.use_agc = '))
        code = compile(ast.Module(body=[setting], type_ignores=[]), 'rec_agc', 'exec')
        rec = SimpleNamespace(use_vst=True, use_procesor=False)
        for stored, expected in (({}, False), ({'use_agc': True}, True), ({'use_agc': False}, False)):
            exec(code, dict(audio_engine=SimpleNamespace(recorder=rec), rec=stored))
            self.assertIs(rec.use_agc, expected)
            self.assertTrue(rec.use_vst)
            self.assertFalse(rec.use_procesor)
        self.assertIn('QCheckBox("Grabar con AGC")', src)
        self.assertIn('"use_agc": getattr(audio_engine.recorder, "use_agc", False)', src)
        self.assertIn('audio_engine.recorder.use_agc = self.chk_rec_agc.isChecked()', src)
        dialog = stream_encoder.EncoderEditDialog(restored)
        self.addCleanup(dialog.close)
        self.assertEqual(dialog.chk_agc.accessibleName(), 'Activar Servicios de Radio AGC en este encoder')
        self.assertTrue(dialog.chk_agc.isChecked())
        dialog.chk_procesor.setChecked(True)
        self.assertTrue(dialog.chk_agc.isChecked())
        dialog.chk_processed.setChecked(True)
        self.assertFalse(dialog.chk_procesor.isChecked())
        self.assertTrue(dialog.chk_agc.isChecked())


class ChainWiring(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.bus = m.BroadcastMasterBus.__new__(m.BroadcastMasterBus)
        cls.bus._procesor_engines = {}
        cls.bus._procesor_lock = threading.RLock()
        cls.bus._procesor_live_settings = None
        cls.bus._procesor_hook_cache = {}
        cls.bus._agc_engines = {}
        cls.bus._processor_master_override = None
        cls.bus._processor_master_cache = {"mtime": None, "value": True, "check_after": 0.0}
        cls.bus.sample_rate = 44100
        cls.tmp = TemporaryDirectory()
        cls.addCleanupClass = None

    def _settings(self, store, protect=True, gain=0.0):
        store.write_text(json.dumps({"bands": [3, 2, 1.5, 2], "gain": gain, "protect": protect}))

    def test_procesor_alone_without_vst_and_exclusivity_rule(self):
        with TemporaryDirectory() as folder:
            store = Path(folder) / 'cfg.json'
            self._settings(store, protect=True)
            self.bus._procesor_store = lambda: str(store)
            # Procesor alone: no VST anywhere (vst_enabled irrelevant here).
            frames = 512
            block = np.full((frames, 2), .2, np.float32)
            out = self.bus._procesor_hook('output:monitor')(block)
            self.assertFalse(np.array_equal(out, block))
            # The exclusivity rule: VST wins if a hand-edited profile marks both.
            self.assertFalse(m._procesor_aplica(True, True))
            self.assertTrue(m._procesor_aplica(False, True))
            self.assertFalse(m._procesor_aplica(True, False))
            self.assertFalse(m._procesor_aplica(False, False))
            for e in self.bus._procesor_engines.values():
                e['engine'].close()
            self.bus._procesor_engines.clear()

    def test_output_checkboxes_are_exclusive_but_both_visible(self):
        src = (ROOT / 'main_app.py').read_text(encoding='utf-8')
        lines = src.splitlines()
        tree = ast.parse(src)
        dlg = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'AudioSettingsDialog')
        init = next(n for n in dlg.body if isinstance(n, ast.FunctionDef) and n.name == '__init__')
        body = next(n for n in ast.walk(init) if isinstance(n, ast.Assign)
                    and lines[n.lineno - 1].strip().startswith('self.effect_checks[name] = {}'))
        loop_body = next(n for n in ast.walk(init) if isinstance(n, ast.For) and body in n.body).body
        first = loop_body.index(body)
        end = next(i for i, n in enumerate(loop_body) if lines[n.lineno - 1].strip().startswith('fx_procesor.toggled.connect('))
        pane = QWidget()
        self.addCleanup(pane.close)
        ns = dict(self=SimpleNamespace(effect_checks={}), audio_config=m.audio_config,
                  QCheckBox=QCheckBox, form=QFormLayout(pane), name='monitor', label='Monitor 1')
        exec(compile(ast.Module(body=loop_body[first:end + 1], type_ignores=[]), 'effects', 'exec'), ns)
        pair = ns['self'].effect_checks['monitor']
        vst, procesor = pair['vst'], pair['procesor']
        self.assertEqual(vst.text(), 'Incluir VST en Monitor 1')
        self.assertEqual(procesor.text(), 'Incluir Servicios de Radio Procesor en Monitor 1')
        self.assertIn('Excluyente', vst.accessibleDescription())
        self.assertIn('Excluyente', procesor.accessibleDescription())
        procesor.setChecked(True)
        self.assertTrue(procesor.isChecked())
        vst.setChecked(True)
        self.assertTrue(vst.isChecked())
        self.assertFalse(procesor.isChecked())
        procesor.setChecked(True)
        self.assertFalse(vst.isChecked())
        procesor.setChecked(False)
        self.assertFalse(vst.isChecked())

    def test_real_driver_processes_hooked_output_and_leaves_others_alone(self):
        with TemporaryDirectory() as folder:
            store = Path(folder) / 'cfg.json'
            self._settings(store, protect=True)
            self.bus._procesor_store = lambda: str(store)
            frames = 480
            drv = NativeCycleDriver.open(frames, 44100)
            self.addCleanup(drv.close)
            drv.add_source('local')
            drv.add_dest('monitor', KIND_PHYSICAL, volume=1.0, preview=True)
            drv.add_dest('monitor2', KIND_PHYSICAL, volume=1.0, preview=True)
            drv.set_hook('monitor', self.bus._procesor_hook('output:monitor'))
            ref = NativeCycleDriver.open(frames, 44100)
            self.addCleanup(ref.close)
            ref.add_source('local')
            ref.add_dest('monitor', KIND_PHYSICAL, volume=1.0, preview=True)
            ref.add_dest('monitor2', KIND_PHYSICAL, volume=1.0, preview=True)
            block = np.full((frames, 2), .35, np.float32)
            drv.submit('local', block); ref.submit('local', block)
            out, plain = drv.run(auto_mask=0), ref.run(auto_mask=0)
            self.assertFalse(np.array_equal(out['monitor'], plain['monitor']))
            np.testing.assert_allclose(out['monitor2'], plain['monitor2'], atol=1e-6)
            np.testing.assert_allclose(out['monitor2'], block, atol=1e-6)
            for e in self.bus._procesor_engines.values():
                e['engine'].close()
            self.bus._procesor_engines.clear()

    def test_legacy_limiter_is_ignored_but_output_boundary_remains(self):
        frames = 480
        block = np.full((frames, 2), .9, np.float32)
        outputs = []
        for protect, ceiling in ((True, -3), (False, 0)):
            with TemporaryDirectory() as folder:
                store = Path(folder) / 'cfg.json'
                extension = Path(folder) / 'techo.json'
                extension.write_text(json.dumps({'ceiling_db': ceiling}))
                self._settings(store, protect=protect, gain=6.0)
                self.bus._procesor_store = lambda: str(store)
                self.bus._processor_ceiling_store = lambda: str(extension)
                hook = self.bus._procesor_hook('output:monitor')
                raw = hook(block)
                self.assertGreater(float(np.abs(raw).max()), 1.0)
                drv = NativeCycleDriver.open(frames, 44100)
                self.addCleanup(drv.close)
                drv.add_source('local')
                drv.add_dest('monitor', KIND_PHYSICAL, volume=1.0, preview=True)
                drv.set_hook('monitor', hook)
                drv.submit('local', block)
                after_boundary = drv.run(auto_mask=0)['monitor']
                self.assertEqual(float(np.abs(after_boundary).max()), 1.0)
                outputs.append(raw.copy())
                for entry in self.bus._procesor_engines.values():
                    entry['engine'].close()
                self.bus._procesor_engines.clear()
        np.testing.assert_array_equal(outputs[0], outputs[1])

    def test_compressor_autosave_reaches_next_block_without_reopening_engine(self):
        from processor_preview import ProcessorDialog, read_output_settings
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'procesor.json'
            ext = Path(folder) / 'techo.json'
            self._settings(path)
            self.bus._procesor_store = lambda: str(path)
            self.bus._processor_ceiling_store = lambda: str(ext)
            self.bus._procesor_live_settings = None
            drv = NativeCycleDriver.open(441, 44100)
            self.addCleanup(drv.close)
            drv.add_source('local')
            drv.add_dest('monitor', KIND_PHYSICAL, volume=1.0, preview=True)
            drv.set_hook('monitor', self.bus._procesor_hook('output:monitor'))
            src = (.4 * np.sin(2 * np.pi * 500 * np.arange(441) / 44100)).astype(np.float32)
            block = np.repeat(src[:, None], 2, axis=1)
            def pump():
                drv.submit('local', block)
                return drv.run(auto_mask=0)['monitor'].copy()
            for _ in range(36):
                before = pump()
            engine = self.bus._procesor_engines['output:monitor']['engine']
            dialog = ProcessorDialog(path, ceiling_store=ext, on_live_change=self.bus._procesor_live_update)
            self.addCleanup(dialog.close)
            threshold = dialog.multiband.bands[1][0]
            threshold.setValue(-35.0)
            self.assertEqual(read_output_settings(path, ext)['compressor'][1][0], -35.0)
            after = [pump() for _ in range(12)]
            self.assertIs(self.bus._procesor_engines['output:monitor']['engine'], engine)
            self.assertTrue(all(np.isfinite(x).all() and np.count_nonzero(x) for x in [before, *after]))
            self.assertLess(float(np.linalg.norm(after[0])), float(np.linalg.norm(before)) * .85)
            self.bus._procesor_live_settings = None
            engine.close()
            self.bus._procesor_engines.clear()

    def test_band_gain_live_update_reaches_running_engine(self):
        with TemporaryDirectory() as folder:
            store = Path(folder) / 'cfg.json'
            self._settings(store, protect=True, gain=6.0)
            self.bus._procesor_store = lambda: str(store)
            block = np.full((480, 2), .9, np.float32)
            hook = self.bus._procesor_hook('output:monitor')
            hook(block)  # crea el motor en marcha
            from unittest.mock import patch
            engine = self.bus._procesor_engines['output:monitor']['engine']
            with patch.object(engine, 'update_settings', wraps=engine.update_settings) as update:
                self.bus._procesor_live_update({'shape': 'Dance', 'bands': [5, 2, 1.5, 2], 'gain': -12.0,
                                                'protect': True, 'ceiling_db': -2.0})
                update.assert_not_called()
                peak = float(np.abs(hook(block)).max())
                update.assert_called_once()
                hook(block)
                update.assert_called_once()
            self.assertIs(engine, self.bus._procesor_engines['output:monitor']['engine'])
            self.bus._procesor_live_settings = None
            self.assertLess(peak, 0.5)
            for e in self.bus._procesor_engines.values():
                e['engine'].close()
            self.bus._procesor_engines.clear()


if __name__ == '__main__':
    unittest.main()
