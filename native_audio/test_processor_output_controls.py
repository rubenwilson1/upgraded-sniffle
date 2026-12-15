"""Per-output Procesor controls and chain wiring. Off-air only: no devices,
no network, no encoders. VST and Procesor are independent; Procesor goes
after VST when both are on (Ruben, 15 dic 2026, 23:32-23:33)."""
import ast
import json
import os
from pathlib import Path
import sys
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

    def test_every_output_has_two_distinct_checkboxes_and_defaults_off(self):
        for name in ('principal', 'master2', 'monitor', 'monitor2'):
            fx = m.audio_config.output_effects[name]
            self.assertIn('vst', fx)
            self.assertIn('procesor', fx)
            self.assertFalse(fx['procesor'])
        src = (ROOT / 'main_app.py').read_text(encoding='utf-8')
        tree = ast.parse(src)
        dlg = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'AudioSettingsDialog')
        init = next(n for n in dlg.body if isinstance(n, ast.FunctionDef) and n.name == '__init__')
        table = next(n for n in ast.walk(init) if isinstance(n, ast.Tuple)
                     and any(isinstance(t, ast.Tuple) and len(t.elts) == 2
                             and isinstance(t.elts[0], ast.Constant) and t.elts[0].value == 'procesor'
                             for t in n.elts))
        labels = [t.elts[1].value for t in table.elts]
        self.assertEqual(labels[-2:], ['VST', 'Servicios de Radio Procesor'])

    def test_upgrade_from_500_keeps_every_procesor_flag_off(self):
        # Saved config from 500 has no procesor keys anywhere.
        saved = {name: {"delay": False, "reverb": True, "vst": True} for name in m.audio_config.output_routes}
        for name in m.audio_config.output_routes:
            m.audio_config.output_effects[name].update(saved.get(name, {}))
            self.assertFalse(m.audio_config.output_effects[name]['procesor'])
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
        self.assertIn('remote_server_use_procesor = bool(config.get("use_procesor", False))', src2)

    def test_recording_procesor_checkbox_is_separate_and_persists(self):
        src = (ROOT / 'main_app.py').read_text(encoding='utf-8')
        lines = src.splitlines()
        tree = ast.parse(src)
        dlg = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'AudioSettingsDialog')
        init = next(n for n in dlg.body if isinstance(n, ast.FunctionDef) and n.name == '__init__')
        first = next(i for i, n in enumerate(init.body) if lines[n.lineno - 1].strip().startswith('self.chk_rec_procesor = QCheckBox('))
        end = next(i for i, n in enumerate(init.body[first:], first) if lines[n.lineno - 1].strip().startswith('l_rec.addRow(self.chk_rec_procesor)'))
        make = compile(ast.Module(body=init.body[first:end + 1], type_ignores=[]), 'dlg', 'exec')
        save = next(n for n in dlg.body if isinstance(n, ast.FunctionDef) and n.name == 'save_settings')
        flag = next(n for n in save.body if lines[n.lineno - 1].strip().startswith('audio_engine.recorder.use_procesor = '))
        pane = QWidget(); form = QFormLayout(pane)
        rec = SimpleNamespace(use_procesor=False)
        ns = dict(self=SimpleNamespace(), l_rec=form, rec=rec, QCheckBox=QCheckBox, QLabel=QLabel)
        exec(make, ns)
        chk = ns['self'].chk_rec_procesor
        self.assertEqual(chk.text(), "Grabar con Servicios de Radio Procesor")
        self.assertFalse(chk.isChecked())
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


class ChainWiring(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.bus = m.BroadcastMasterBus.__new__(m.BroadcastMasterBus)
        cls.bus._procesor_engines = {}
        cls.bus._procesor_hook_cache = {}
        cls.bus.sample_rate = 44100
        cls.tmp = TemporaryDirectory()
        cls.addCleanupClass = None

    def _settings(self, store, protect=True, gain=0.0):
        store.write_text(json.dumps({"bands": [3, 2, 1.5, 2], "gain": gain, "protect": protect}))

    def test_order_vst_then_procesor_and_procesor_alone_without_vst(self):
        with TemporaryDirectory() as folder:
            store = Path(folder) / 'cfg.json'
            self._settings(store, protect=True)
            self.bus._procesor_store = lambda: str(store)
            calls = []
            def fake_vst(block):
                calls.append('vst')
                return block
            procesor_hook = self.bus._procesor_hook('output:monitor')
            def spy_procesor(block):
                calls.append('procesor')
                return procesor_hook(block)
            combined = self.bus._chain_output_hooks(fake_vst, spy_procesor)
            frames = 512
            block = np.full((frames, 2), .2, np.float32)
            out = combined(block)
            self.assertEqual(calls, ['vst', 'procesor'])
            self.assertFalse(np.array_equal(out, block))
            # Procesor alone: no VST anywhere (vst_enabled irrelevant here).
            alone = self.bus._chain_output_hooks(None, procesor_hook)
            self.assertIsNotNone(alone)
            out2 = alone(block)
            self.assertFalse(np.array_equal(out2, block))
            # Neither: no hook at all.
            self.assertIsNone(self.bus._chain_output_hooks(None, None))
            for e in self.bus._procesor_engines.values():
                e['engine'].close()
            self.bus._procesor_engines.clear()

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
            # Peak protection on: Dance ceiling is -0.5 dBFS.
            ceiling = 10 ** (-0.5 / 20)
            self.assertLessEqual(float(np.abs(out['monitor']).max()), ceiling + 1e-3)
            for e in self.bus._procesor_engines.values():
                e['engine'].close()
            self.bus._procesor_engines.clear()

    def test_peak_protection_follows_its_checkbox(self):
        frames = 480
        block = np.full((frames, 2), .9, np.float32)
        ceiling = 10 ** (-0.5 / 20)
        peaks = {}
        for protect in (True, False):
            with TemporaryDirectory() as folder:
                store = Path(folder) / 'cfg.json'
                self._settings(store, protect=protect, gain=6.0)
                self.bus._procesor_store = lambda: str(store)
                drv = NativeCycleDriver.open(frames, 44100)
                drv.add_source('local')
                drv.add_dest('monitor', KIND_PHYSICAL, volume=1.0, preview=True)
                drv.set_hook('monitor', self.bus._procesor_hook('output:monitor'))
                drv.submit('local', block)
                peaks[protect] = float(np.abs(drv.run(auto_mask=0)['monitor']).max())
                drv.close()
                for e in self.bus._procesor_engines.values():
                    e['engine'].close()
                self.bus._procesor_engines.clear()
        self.assertLessEqual(peaks[True], ceiling + 1e-3)
        self.assertGreater(peaks[False], peaks[True])


if __name__ == '__main__':
    unittest.main()
