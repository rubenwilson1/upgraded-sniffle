"""Monitor routing parity with synthetic input; no audio devices or plug-ins."""
import ast
import logging
import os
import threading
from collections import deque
from pathlib import Path
import unittest
from types import SimpleNamespace as NS

import numpy as np

from native_audio.test_native_bus import make_cfg, make_state
from native_bus import NativeBus
from native_cycle import NativeCycleDriver, KIND_MASTER, KIND_RECORD, KIND_ENCODER, KIND_PHYSICAL
from native_engine import NativeEngine
from native_fx import NativeChannelChain
from monitor_effects import routes_for_output

RATE, FRAMES = 48000, 4800


def _app_methods(config):
    src = Path(__file__).resolve().parents[1] / 'main_app.py'
    tree = ast.parse(src.read_text(encoding='utf-8'))
    cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == 'BroadcastMasterBus')
    methods = [node for node in cls.body if isinstance(node, ast.FunctionDef)
               and node.name in ('submit_audio', '_native_cycle_setup')]
    class LocalBuffer(deque):
        @property
        def frames(self):
            return sum(map(len, self))

    class NoNativeQueue:
        def __init__(self):
            raise RuntimeError('test uses the Python-side queue')

    scope = dict(audio_config=config, INPUT_COUNT=8,
                 encoder_manager=NS(encoders=[NS(id=1, processed=True, is_connected=True)]),
                 NativeCycleDriver=NativeCycleDriver, NativeBusQueue=NS(open=lambda *a: None),
                 KIND_MASTER=KIND_MASTER, KIND_RECORD=KIND_RECORD, KIND_ENCODER=KIND_ENCODER,
                 KIND_PHYSICAL=KIND_PHYSICAL, logging=logging, os=os, routes_for_output=routes_for_output,
                 ensure_stereo_float32=lambda audio: np.ascontiguousarray(audio, dtype=np.float32),
                 NativeAudioQueue=NoNativeQueue, AudioChunkBuffer=LocalBuffer)
    exec(compile(ast.Module(body=methods, type_ignores=[]), str(src), 'exec'), scope)
    return scope['submit_audio'], scope['_native_cycle_setup']


class MonitorLayerRoutingTests(unittest.TestCase):
    def test_mic_and_line_effects_change_only_the_selected_monitor(self):
        cfg = make_cfg()
        cfg.output_device = lambda name: 0
        for name in ('principal', 'master2'):
            cfg.output_effects[name].update(delay=True, reverb=True)
        probe = NativeBus.open(FRAMES, RATE, cfg.output_routes)
        if probe is None:
            self.skipTest('biblioteca nativa no disponible')
        self.addCleanup(probe.close)
        chain = NativeChannelChain(RATE)
        self.assertTrue(chain.available)
        self.addCleanup(chain.close)
        modulation = NS(enabled=False, rate=1, depth=0, delay=10, width=100, mix=0)
        self.assertTrue(chain.sync(NS(
            noise_gate=NS(enabled=False, threshold_db=-35, attack_ms=1, hold_ms=10, release_ms=10, reduction_db=-60),
            stereo_chorus=modulation, stereo_flanger=modulation,
            stereo_delay=NS(enabled=True, delay_left_ms=10, delay_right_ms=12, feedback=0, mix=100),
            stereo_reverb=NS(enabled=True, predelay_ms=0, decay_time=.4, damping=30, width=100, mix=70))))
        x = np.zeros((FRAMES, 2), dtype=np.float32)
        x[150] = .2
        wet, base, delay, reverb = chain.process(x)
        np.testing.assert_array_equal(base, x)
        for sample in (wet, delay, reverb):
            self.assertFalse(np.allclose(sample, base))
        submit, setup = _app_methods(cfg)
        state = make_state()
        vst_calls = []

        def track_effect(name):
            def process(block):
                vst_calls.append(name)
                return block * .5
            return NS(process=process)

        state.__dict__.update(_ndriver=None, _ndriver_sig=None, _ndriver_graveyard=[],
                              block_size=FRAMES, sample_rate=RATE, _physical_queues={},
                              _ndriver_drain_queues={}, _npump=False, recorder=None, vst_enabled=True,
                              vst_encoders={}, vst_chain=NS(process=lambda block: block),
                              vst_outputs={name: track_effect(name) for name in cfg.output_routes})
        modes = [(False,False,base),(True,False,delay),(False,True,reverb),(True,True,wet)]
        try:
            for sid in ('mic_1', 'line_1'):
                for i, (d,r,expected) in enumerate(modes):
                    with self.subTest(source=sid, delay=d, reverb=r):
                        d2,r2,expected2 = modes[(i + 1) % len(modes)]
                        cfg.output_effects['monitor'].update(delay=d, reverb=r, vst=i % 2 == 0)
                        cfg.output_effects['monitor2'].update(delay=d2, reverb=r2, vst=i % 2 == 1)
                        # The old fallback only handles the built-in effect layers; the outer
                        # audio loop continues to apply VST independently of the fallback bus.
                        capture = NS(sample_rate=RATE, _sources={}, _dry={}, _nbus=probe,
                                     _variants={key: {} for key in ('none', 'delay', 'reverb')},
                                     _lock=threading.Lock())
                        submit(capture, sid, wet, RATE, x, {'delay': delay, 'reverb': reverb, 'none': base})
                        self.assertIs(capture._nbus, probe)
                        probe.sync(cfg,state)
                        probe.step()
                        fallback_outputs = {name: probe.pull(name) for name in cfg.output_routes}
                        for name, want in (('monitor', expected), ('monitor2', expected2),
                                           ('principal', wet), ('master2', wet)):
                            np.testing.assert_allclose(fallback_outputs[name], want, atol=1e-6, err_msg=name)
                        setup(state)
                        drv = state._ndriver
                        drv.add_source(sid, NativeEngine._flags(sid, (), (), None))
                        for k, sample in enumerate((wet,x,delay,reverb,base)):
                            drv.submit(sid,sample,k)
                        vst_calls.clear()
                        out = drv.run()
                        self.assertEqual(vst_calls, ['monitor' if i % 2 == 0 else 'monitor2'])
                        expected_outputs = {'monitor': expected*(.5 if i % 2 == 0 else 1),
                                            'monitor2': expected2*(.5 if i % 2 == 1 else 1),
                                            'principal':wet,'master2':wet,'master':wet,'encoder:1':wet}
                        for name,want in expected_outputs.items():
                            np.testing.assert_allclose(out[name],want,atol=1e-6,err_msg=name)
        finally:
            if state._ndriver is not None:
                state._ndriver.close()
