"""AGC en tiempo real y interruptor maestro del Procesor."""
import json
import os
from pathlib import Path
import sys
import threading
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest

if sys.platform != 'win32':
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import numpy as np
from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import main_app as m
from agc import AgcProcessor, read_agc_settings, AGC_START, response_path


def rms_db(block):
    return 20 * np.log10(max(float(np.sqrt(np.mean(block * block))), 1e-9))


def run(processor, block, seconds, rate):
    out = []
    for _ in range(int(seconds * rate / len(block))):
        out.append(processor.process(block))
    return np.concatenate(out)


class AgcSettings(unittest.TestCase):
    def test_defaults_on_missing_file_and_roundtrip(self):
        with TemporaryDirectory() as folder:
            store = Path(folder) / 'agc.json'
            self.assertEqual(read_agc_settings(store), AGC_START)
            store.write_text(json.dumps({'enabled': True, 'target_db': -20.0, 'max_boost_db': 9.0}))
            self.assertEqual(read_agc_settings(store), {'enabled': True, 'target_db': -20.0, 'max_boost_db': 9.0, 'response_seconds': 3.0})

    def test_invalid_values_rejected(self):
        with TemporaryDirectory() as folder:
            store = Path(folder) / 'agc.json'
            for bad in ({'enabled': 'sí', 'target_db': -18.0, 'max_boost_db': 12.0},
                        {'enabled': True, 'target_db': -50.0, 'max_boost_db': 12.0},
                        {'enabled': True, 'target_db': -18.0, 'max_boost_db': 99.0},
                        {'enabled': True, 'target_db': -18.0},
                        {'enabled': True, 'target_db': -18.0, 'max_boost_db': 12.0, 'extra': 1}):
                store.write_text(json.dumps(bad))
                with self.assertRaises(ValueError):
                    read_agc_settings(store)


class AgcEngine(unittest.TestCase):
    rate = 48000

    def block(self, rms_amplitude, seconds_blocks=0.1):
        t = np.arange(int(self.rate * seconds_blocks)) / self.rate
        wave = rms_amplitude * np.sqrt(2) * np.sin(2 * np.pi * 220 * t)
        return np.stack([wave, wave], axis=1).astype(np.float32)

    def test_quiet_programme_rises_toward_target_capped_by_max_boost(self):
        proc = AgcProcessor(self.rate, {'enabled': True, 'target_db': -18.0, 'max_boost_db': 12.0})
        out = run(proc, self.block(10 ** (-36 / 20)), 12, self.rate)
        final = rms_db(out[-4800:])
        # Objetivo -18 con realce máximo +12 desde -36: converge a -24, no más.
        self.assertGreater(final, -26.0)
        self.assertLess(final, -22.0)

    def test_loud_programme_is_reduced_toward_target(self):
        proc = AgcProcessor(self.rate, {'enabled': True, 'target_db': -18.0, 'max_boost_db': 12.0})
        out = run(proc, self.block(10 ** (-6 / 20)), 12, self.rate)
        final = rms_db(out[-4800:])
        self.assertGreater(final, -20.0)
        self.assertLess(final, -16.0)

    def test_silence_gate_does_not_boost_noise(self):
        proc = AgcProcessor(self.rate, {'enabled': True, 'target_db': -18.0, 'max_boost_db': 12.0})
        run(proc, self.block(10 ** (-36 / 20)), 12, self.rate)
        silence = np.zeros((4800, 2), np.float32)
        out = run(proc, silence, 6, self.rate)
        self.assertEqual(float(np.abs(out).max()), 0.0)
        # Tras la pausa la ganancia vuelve a 0 dB: no realza lo que entre después de golpe.
        tail = run(proc, self.block(10 ** (-36 / 20)), 1, self.rate)
        self.assertLess(rms_db(tail[:480]), -33.0)

    def test_peak_ceiling_limits_boost(self):
        proc = AgcProcessor(self.rate, {'enabled': True, 'target_db': -18.0, 'max_boost_db': 24.0})
        # RMS bajo (-30 dB) con picos a -2 dBFS: el techo -1 dBFS solo admite +1 dB.
        block = self.block(10 ** (-30 / 20))
        block[::2400] = 10 ** (-2 / 20)
        out = run(proc, block, 12, self.rate)
        self.assertLessEqual(float(np.abs(out).max()), 10 ** (-1 / 20) * 1.02)

    def test_gain_ramp_has_no_steps(self):
        proc = AgcProcessor(self.rate, {'enabled': True, 'target_db': -18.0, 'max_boost_db': 12.0})
        block = self.block(10 ** (-36 / 20))
        prev = proc.process(block)
        for _ in range(4):
            cur = proc.process(block)
            joint = np.concatenate([prev[-64:], cur[:64]])
            steps = np.abs(np.diff(joint[:, 0]))
            self.assertLess(float(steps.max()), 0.01)
            prev = cur

    def test_short_level_changes_do_not_pull_gain_up_and_down(self):
        proc = AgcProcessor(self.rate, dict(AGC_START))
        quiet = self.block(10 ** (-27 / 20), .02)
        louder = self.block(10 ** (-18 / 20), .02)
        for _ in range(600):
            proc.process(quiet)
        gain = []
        for i in range(400):
            sample = quiet if (i // 12) % 2 else louder
            out = proc.process(sample)
            gain.append(rms_db(out) - rms_db(sample))
        self.assertLess(max(abs(np.diff(gain))), .05)
        self.assertLess(np.ptp(gain[-100:]), 2.0)
        quiet_noise = np.full((960, 2), .0001, np.float32)
        np.testing.assert_allclose(proc.process(quiet_noise), quiet_noise, atol=1e-8)

    def test_response_seconds_controls_following_speed_and_can_update_live(self):
        fast = AgcProcessor(self.rate, dict(AGC_START, response_seconds=1.0))
        slow = AgcProcessor(self.rate, dict(AGC_START, response_seconds=12.0))
        quiet = self.block(10 ** (-29 / 20), .02)
        loud = self.block(10 ** (-16 / 20), .02)
        for _ in range(650):
            fast.process(quiet); slow.process(quiet)
        for _ in range(300):
            a, b = fast.process(loud), slow.process(loud)
        self.assertLess(rms_db(a), rms_db(b) - 3.0)
        slow.update_settings(dict(AGC_START, response_seconds=1.5))
        self.assertEqual(slow.response_seconds, 1.5)

    def test_update_settings_changes_behaviour(self):
        proc = AgcProcessor(self.rate, {'enabled': True, 'target_db': -18.0, 'max_boost_db': 12.0})
        proc.update_settings({'target_db': -12.0, 'max_boost_db': 20.0})
        self.assertEqual(proc.target_db, -12.0)
        self.assertEqual(proc.max_boost_db, 20.0)


class PreviewChain(unittest.TestCase):
    def test_preview_chain_runs_agc_before_procesor(self):
        calls = []

        class Fake:
            def __init__(self, name):
                self.name = name

            def process(self, block):
                calls.append(self.name)
                return block

            def close(self):
                calls.append(self.name + '.close')

        make = m._compose_preview([lambda rate: Fake('agc'), lambda rate: Fake('procesor')])
        chain = make(48000)
        block = np.zeros((8, 2), np.float32)
        self.assertIs(chain.process(block), block)
        self.assertEqual(calls, ['agc', 'procesor'])
        chain.close()
        self.assertEqual(calls, ['agc', 'procesor', 'agc.close', 'procesor.close'])

    def test_real_agc_stage_in_preview_chain(self):
        from agc import AgcProcessor
        make = m._compose_preview([lambda rate: AgcProcessor(rate, {'enabled': True, 'target_db': -12.0, 'max_boost_db': 18.0})])
        chain = make(48000)
        quiet = np.full((4800, 2), .01, np.float32)
        out = chain.process(quiet)
        self.assertGreater(float(np.abs(out).max()), float(np.abs(quiet).max()))


class MasterSwitchAndBusWiring(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def bus(self):
        bus = m.BroadcastMasterBus.__new__(m.BroadcastMasterBus)
        bus._procesor_engines = {}
        bus._procesor_lock = threading.RLock()
        bus._procesor_live_settings = None
        bus._agc_live_settings = None
        bus._output_effect_hooks = {}
        bus._procesor_hook_cache = {}
        bus._agc_engines = {}
        bus._processor_master_override = None
        bus._processor_master_cache = {"mtime": None, "value": True, "check_after": 0.0}
        bus.sample_rate = 44100
        return bus

    def test_master_off_bypasses_processing(self):
        with TemporaryDirectory() as folder:
            store = Path(folder) / 'cfg.json'
            store.write_text(json.dumps({"bands": [3, 2, 1.5, 2], "gain": 12, "protect": True}))
            bus = self.bus()
            bus._procesor_store = lambda: str(store)
            master = Path(folder) / 'procesor-activo.json'
            bus._processor_master_store = lambda: str(master)
            block = np.full((256, 2), .2, np.float32)
            processed = bus._procesor_apply('output:monitor', block)
            self.assertFalse(np.array_equal(processed, block))
            master.write_text(json.dumps({"enabled": False}))
            bus._processor_master_cache = {"mtime": None, "value": True, "check_after": 0.0}
            clean = bus._procesor_apply('output:monitor', block)
            self.assertTrue(np.array_equal(clean, block))

    def test_agc_disabled_bypasses_and_enabled_processes(self):
        with TemporaryDirectory() as folder:
            store = Path(folder) / 'agc.json'
            bus = self.bus()
            bus._agc_store = lambda: str(store)
            block = np.full((4800, 2), .01, np.float32)
            store.write_text(json.dumps({'enabled': False, 'target_db': -18.0, 'max_boost_db': 12.0}))
            self.assertTrue(np.array_equal(bus._agc_apply('output:monitor', block), block))
            store.write_text(json.dumps({'enabled': True, 'target_db': -18.0, 'max_boost_db': 12.0}))
            bus._agc_engines = {}  # fuerza relectura (en producción tarda como mucho 1 s)
            out = bus._agc_apply('output:monitor', block)
            self.assertGreater(float(np.abs(out).max()), float(np.abs(block).max()))

    def test_agc_save_roundtrip_and_live_update(self):
        with TemporaryDirectory() as folder:
            store = Path(folder) / 'agc.json'
            bus = self.bus()
            bus._agc_store = lambda: str(store)
            self.assertTrue(bus._agc_save({'enabled': True, 'target_db': -20.0, 'max_boost_db': 8.0, 'response_seconds': 8.0}))
            saved = json.loads(store.read_text())
            self.assertEqual(saved, {'enabled': True, 'target_db': -20.0, 'max_boost_db': 8.0})
            self.assertEqual(json.loads(response_path(store).read_text()), {'response_seconds': 8.0})
            engine = bus._agc_engine('output:monitor')
            self.assertEqual(engine.target_db, -20.0)
            self.assertEqual(engine.response_seconds, 8.0)
            bus._agc_live_update({'target_db': -14.0, 'max_boost_db': 6.0})
            self.assertEqual(engine.target_db, -20.0)
            self.assertIs(bus._agc_engine('output:monitor'), engine)
            self.assertEqual(engine.target_db, -14.0)

    def test_driver_rebuild_does_not_release_live_or_retired_queue_before_join(self):
        import weakref
        from types import SimpleNamespace
        class QueueOwner:
            pass
        bus = self.bus()
        bus.block_size = 480
        bus._ndriver_sig = None
        bus._physical_queues = {}
        bus._npump = False
        bus.vst_enabled = False
        bus.recorder = None
        bus._ndriver_refs = {("deck_1_Principal", 0): QueueOwner()}
        bus._ndriver_graveyard = [QueueOwner()]
        live, retired = (weakref.ref(q) for q in (*bus._ndriver_refs.values(), *bus._ndriver_graveyard))
        def close_old():
            self.assertIsNotNone(live(), "the native pump still borrows this queue while joining")
            self.assertIsNotNone(retired(), "the native pump may be between read and detach")
        bus._ndriver = bus._npumped_driver = SimpleNamespace(close=close_old)
        with patch.object(m, 'audio_config', m.AudioDevicesConfig()), patch.object(m, 'encoder_manager', SimpleNamespace(encoders=[])):
            bus._native_cycle_setup()
        self.addCleanup(bus._ndriver.close)
        self.assertIsNone(bus._npumped_driver)
        self.assertIsNone(live())
        self.assertIsNone(retired())

    def test_real_cpp_output_from_application_routing(self):
        from types import SimpleNamespace
        from native_engine import NativeEngine
        bus = self.bus()
        bus.block_size = 480
        bus._ndriver = bus._ndriver_sig = None
        bus._physical_queues = {}
        bus._npump = False
        bus.vst_enabled = False
        bus.recorder = None
        bus._agc_live_update({'enabled': True, 'target_db': -18.0, 'max_boost_db': 12.0})
        cfg = m.AudioDevicesConfig()
        cfg.output_device = lambda name: 0
        cfg.output_volumes = dict.fromkeys(cfg.output_routes, 100)
        cfg.output_effects['monitor']['agc'] = True
        with patch.object(m, 'audio_config', cfg), patch.object(m, 'encoder_manager', SimpleNamespace(encoders=[])):
            bus._native_cycle_setup()
            drv = bus._ndriver
            self.addCleanup(drv.close)
            sid = 'deck_1_Principal'
            drv.add_source(sid, NativeEngine._flags(sid, (), (), None))
            t = np.arange(bus.block_size) / bus.sample_rate
            sig = (.012 * np.sin(2*np.pi*441*t) + .008 * np.sin(2*np.pi*882*t)).astype(np.float32)
            pcm = np.ascontiguousarray(np.column_stack((sig, sig)))
            for _ in range(1300):
                for variant in range(5):
                    drv.submit(sid, pcm, variant)
                out = drv.run()
            wet_db, dry_db = rms_db(out['monitor']), rms_db(out['monitor2'])
            self.assertGreater(wet_db - dry_db, 10.0)
            np.testing.assert_allclose(out['monitor2'], pcm, atol=1e-6)
            print(f'AGC C++ PCM: monitor {wet_db:.2f} dBFS, monitor2 {dry_db:.2f} dBFS', flush=True)
            bus._agc_live_update({'enabled': False})
            bus._native_cycle_setup()
            self.assertIs(bus._ndriver, drv)
            for variant in range(5):
                drv.submit(sid, pcm, variant)
            out = drv.run()
            np.testing.assert_allclose(out['monitor'], out['monitor2'], atol=1e-6)

    def test_native_encoder_and_recorder_agc_are_independent_and_default_dry(self):
        from types import SimpleNamespace as NS
        from native_engine import NativeEngine
        bus = self.bus()
        bus.block_size = 480
        bus._ndriver = bus._ndriver_sig = None
        bus._physical_queues = {}
        bus._ndriver_drain_queues = {}
        bus._npump = False
        bus.vst_enabled = False
        bus.recorder = NS(processed=False, use_vst=False, use_agc=True)
        bus.vst_encoders = {}
        bus._agc_live_update({'enabled': True})
        cfg = m.AudioDevicesConfig()
        cfg.output_device = lambda name: 0
        cfg.output_volumes = dict.fromkeys(cfg.output_routes, 100)
        encoders = [NS(id=i, processed=False, procesor=False, agc=i == 1, is_connected=True) for i in (1, 2)]
        with patch.object(m, 'audio_config', cfg), patch.object(m, 'encoder_manager', NS(encoders=encoders)), \
                patch.object(m.NativeBusQueue, 'open', return_value=None):
            bus._native_cycle_setup()
            drv = bus._ndriver
            self.addCleanup(drv.close)
            sid = 'deck_1_Principal'
            drv.add_source(sid, NativeEngine._flags(sid, (), (), None))
            t = np.arange(bus.block_size) / bus.sample_rate
            sig = (.008 * np.sin(2*np.pi*441*t)).astype(np.float32)
            dry = np.ascontiguousarray(np.column_stack((sig, sig)))
            wet = dry * 3
            def cycle():
                drv.submit(sid, wet, 0)
                drv.submit(sid, dry, 1)
                return drv.run()
            for _ in range(1300):
                out = cycle()
            np.testing.assert_allclose(out['encoder:2'], dry, atol=1e-6)
            self.assertGreater(rms_db(out['encoder:1']) - rms_db(dry), 10)
            self.assertGreater(rms_db(out['recording']) - rms_db(dry), 10)
            self.assertNotEqual(id(bus._agc_engines['recording']['engine']), id(bus._agc_engines['encoder:1']['engine']))
            bus._agc_live_update({'enabled': False})
            out = cycle()
            np.testing.assert_allclose(out['encoder:1'], dry, atol=1e-6)
            np.testing.assert_allclose(out['recording'], dry, atol=1e-6)

    def test_scheduled_remote_reaches_encoder_procesor_after_master_vst(self):
        from types import SimpleNamespace as NS
        from native_engine import NativeEngine
        from remote_audio import RemoteAudioRouter
        bus = self.bus()
        bus.block_size = 480
        bus._ndriver = bus._ndriver_sig = None
        bus._physical_queues, bus._ndriver_drain_queues = {}, {}
        bus._npump = False
        bus.vst_enabled = True
        bus.vst_encoders = {}
        bus.recorder = None
        bus.vst_chain = NS(process=lambda x: x * 2.0)
        bus._procesor_live_update({'shape': 'Dance', 'bands': [3, 2, 1.5, 2], 'gain': 6.0, 'protect': True})
        bus._agc_live_update({'enabled': True})
        cfg = m.AudioDevicesConfig()
        cfg.output_device = lambda name: 0
        encoders = [NS(id=1, processed=False, procesor=True, agc=False, is_connected=True),
                    NS(id=2, processed=False, procesor=False, agc=False, is_connected=True),
                    NS(id=3, processed=True, procesor=False, agc=True, is_connected=True),
                    NS(id=4, processed=True, procesor=False, agc=False, is_connected=True),
                    NS(id=5, processed=False, procesor=True, agc=True, is_connected=True)]
        with patch.object(m, 'audio_config', cfg), patch.object(m, 'encoder_manager', NS(encoders=encoders)), \
                patch.object(m.NativeBusQueue, 'open', return_value=None):
            bus._native_cycle_setup()
            drv = bus._ndriver
            self.addCleanup(drv.close)
            receiver = RemoteAudioRouter().receivers[0]
            receiver.buffer_ms = 100
            receiver.enabled = receiver.automatic_active = True
            receiver.muted = False
            receiver.volume = 1.0
            drv.receiver_config(0, receiver, [])
            mask = drv.mask_of([f'encoder:{e.id}' for e in encoders])
            t = np.arange(bus.block_size) / bus.sample_rate
            sig = (.012 * np.sin(2*np.pi*441*t)).astype(np.float32)
            pcm = np.ascontiguousarray(np.column_stack((sig, sig)))
            for _ in range(1300):
                drv.receiver_receive(0, pcm)
                out = drv.run(auto_mask=mask, slot_order=())
            np.testing.assert_allclose(out['encoder:2'], pcm, atol=1e-6)
            # Master VST never doubles the automatic remote, with or without AGC.
            np.testing.assert_allclose(out['encoder:4'], pcm, atol=1e-6)
            self.assertGreater(rms_db(out['encoder:1']) - rms_db(pcm), 4.)
            self.assertGreater(rms_db(out['encoder:3']) - rms_db(pcm), 10.)
            # Trace PCM through the two real effects on the same route, not just
            # whether the final block differs. Instrument only one stable block.
            trace = []
            orig_agc, orig_procesor = bus._agc_apply, bus._procesor_apply
            def trace_stage(tag, effect):
                def run_stage(key, block):
                    result = effect(key, block)
                    if key == 'encoder:5':
                        trace.append((tag, block.copy(), result.copy()))
                    return result
                return run_stage
            with patch.object(bus, '_agc_apply', trace_stage('agc', orig_agc)), \
                    patch.object(bus, '_procesor_apply', trace_stage('procesor', orig_procesor)):
                drv.receiver_receive(0, pcm)
                out = drv.run(auto_mask=mask, slot_order=())
            self.assertEqual([t[0] for t in trace], ['agc', 'procesor'])
            np.testing.assert_allclose(trace[0][1], pcm, atol=1e-6)
            self.assertGreater(rms_db(trace[0][2]) - rms_db(trace[0][1]), 10.0)
            np.testing.assert_array_equal(trace[0][2], trace[1][1])
            self.assertGreater(rms_db(trace[1][2]) - rms_db(trace[1][1]), 4.0)
            np.testing.assert_allclose(out['encoder:5'], trace[1][2], atol=1e-6)
            print('Automatic remote encoder: PCM AGC {:.2f} dB, then Procesor {:.2f} dB'.format(
                rms_db(trace[0][2]) - rms_db(trace[0][1]), rms_db(trace[1][2]) - rms_db(trace[1][1])), flush=True)
            bus._processor_master_override = False
            bus._agc_live_update({'enabled': False})
            drv.receiver_receive(0, pcm)
            out = drv.run(auto_mask=mask, slot_order=())
            np.testing.assert_allclose(out['encoder:1'], pcm, atol=1e-6)
            np.testing.assert_allclose(out['encoder:3'], pcm, atol=1e-6)
            np.testing.assert_allclose(out['encoder:5'], pcm, atol=1e-6)
            drv.receiver_receive(0, pcm)
            out = drv.run(auto_mask=mask, event_active=True, slot_order=())
            np.testing.assert_allclose(out['encoder:1'], 0., atol=1e-6)

    def test_agc_precedes_procesor_only_in_marked_destination(self):
        bus = self.bus()
        block = np.ones((8, 2), np.float32) * .01
        seen = []
        def agc(key, pcm):
            seen.append(('agc', key))
            return pcm * 2
        def procesor(key, pcm):
            seen.append(('procesor', key))
            return pcm + .1
        bus._agc_apply = agc
        bus._procesor_apply = procesor
        hook = bus._destination_effect_hook('recording', None, True, True)
        self.assertIs(hook, bus._destination_effect_hook('recording', None, True, True))
        np.testing.assert_allclose(hook(block), block * 2 + .1)
        self.assertEqual(seen, [('agc', 'recording'), ('procesor', 'recording')])


if __name__ == '__main__':
    unittest.main()
