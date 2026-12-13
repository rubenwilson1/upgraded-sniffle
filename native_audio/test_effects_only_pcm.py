"""Pure effects returns: no direct PCM, real tail, no unrelated routing."""
import sys
from pathlib import Path
import unittest
from unittest.mock import patch

import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from delay import StereoDelayEffect
import native_mixer


class EffectsOnlyPCM(unittest.TestCase):
    def test_builtin_effects_can_return_tail_without_direct_pcm(self):
        block = np.zeros((4800, 2), np.float32)
        block[32] = (.5, -.25)
        for fx in (StereoDelayEffect,):
            for force_fallback in (False, True):
                with self.subTest(fx=fx.__name__, fallback=force_fallback):
                    mixed, wet = fx(), fx()
                    np.testing.assert_array_equal(wet.process(block, wet_only=True), np.zeros_like(block))
                    for effect in (mixed, wet):
                        effect.enabled = True
                        effect.mix = .47
                        effect.delay_left_ms, effect.delay_right_ms = 25, 29
                    # Stub only the native-library handle for the fallback run.
                    with patch.object(native_mixer, '_lib', None if force_fallback else native_mixer._lib):
                        normal = mixed.process(block)
                        only = wet.process(block, wet_only=True)
                    self.assertGreater(np.max(np.abs(only)), 1e-5)
                    np.testing.assert_array_equal(only[:200], 0)
                    dry_gain = 1 - .47
                    np.testing.assert_allclose(normal, only + block * dry_gain, atol=1e-6)

    def test_only_selected_monitor_receives_the_return(self):
        from monitor_effects import effect_return_id, routes_for_output
        from native_audio.test_native_bus import make_cfg, make_state
        from native_bus import NativeBus
        from native_cycle import NativeCycleDriver, KIND_PHYSICAL, KIND_ENCODER, KIND_MASTER, KIND_RECORD
        from native_engine import NativeEngine
        from native_mixer import NativeBusQueue, programme_routes

        frames, rate = 4800, 44100
        direct = np.zeros((frames, 2), np.float32)
        direct[32] = .5
        echo = StereoDelayEffect(rate)
        echo.enabled = True
        echo.delay_left_ms = echo.delay_right_ms = 25
        d = echo.process(direct, wet_only=True)
        self.assertGreater(np.max(np.abs(d)), 0)
        air = direct + d
        for sid in ('mic_1', 'line_1'):
            for target in ('monitor', 'monitor2'):
                other = 'monitor2' if target == 'monitor' else 'monitor'
                for delay, verb in ((False, False), (True, False), (False, True), (True, True)):
                    with self.subTest(source=sid, target=target, delay=delay, reverb=verb):
                        cfg = make_cfg()
                        cfg.monitor_effect_only = {target: {sid: True}}
                        cfg.output_effects[target].update(delay=delay, reverb=verb)
                        cfg.output_effects['principal'].update(delay=True, reverb=True)
                        cfg.output_routes[other][sid] = False
                        routes = {name: routes_for_output(cfg, name) for name in cfg.output_routes}
                        returns = {effect_return_id(sid, 'delay'): d}
                        expected = d if delay else np.zeros_like(d)
                        layers = {'wet': {sid: air, **returns}, 'dry': {sid: direct},
                                  'none': {sid: direct}, 'delay': {sid: direct+d}, 'reverb': {sid: direct}}
                        self.assertEqual(programme_routes(layers['wet'], None, False, False, False, None), [sid])
                        fallback = NativeBus.open(frames, rate, cfg.output_routes)
                        cycle = NativeCycleDriver.open(frames, rate)
                        if fallback is None or cycle is None:
                            self.skipTest('requires native mixer')
                        output = NativeBusQueue(native_mixer._lib, frames, 3)
                        self.assertIsNotNone(output)
                        try:
                            cycle.add_dest(target, KIND_PHYSICAL, preview=True, variant=0, routes=routes[target])
                            cycle.add_dest(other, KIND_PHYSICAL, preview=True, variant=0, routes=routes[other])
                            cycle.add_dest('master', KIND_MASTER, routes={sid: True})
                            cycle.add_dest('recording', KIND_RECORD)
                            cycle.add_dest('encoder:1', KIND_ENCODER, routes={sid: True})
                            cycle.attach_output(target, output)
                            for name, number in (('wet', 0), ('dry', 1), ('delay', 2), ('reverb', 3), ('none', 4)):
                                for src, samples in layers[name].items():
                                    cycle.add_source(src, NativeEngine._flags(src, (), (), None))
                                    cycle.submit(src, samples, number)
                                    fallback.submit(name, src, samples)
                            fallback.sync(cfg, make_state())
                            fallback.step()
                            out = cycle.run()
                            monitor_pcm = output.get(timeout=.5)
                            np.testing.assert_allclose(monitor_pcm, expected, atol=1e-6)
                            np.testing.assert_array_equal(monitor_pcm[:200], 0)
                            np.testing.assert_allclose(fallback.pull(target), expected, atol=1e-6)
                            np.testing.assert_allclose(out[other], 0, atol=1e-6)
                            np.testing.assert_allclose(fallback.pull(other), 0, atol=1e-6)
                            for name in ('master', 'recording', 'encoder:1'):
                                np.testing.assert_allclose(out[name], air, atol=1e-6)
                            np.testing.assert_allclose(fallback.pull('principal'), air, atol=1e-6)
                        finally:
                            cycle.close()
                            fallback.close()
                            output.close()

    def test_capture_worker_feeds_both_monitors_and_does_not_feed_dry(self):
        import ast
        import logging
        import threading
        from collections import deque
        from types import SimpleNamespace as S
        import native_fx
        from monitor_effects import effect_return_id, needs_effect_return
        from native_audio.test_monitor_layer_routing import _app_methods
        from native_audio.test_native_bus import make_cfg, make_state
        from native_engine import NativeEngine

        self.assertTrue(native_fx.HAS_NATIVE)
        tree = ast.parse(Path(__file__).resolve().parents[1].joinpath('main_app.py').read_text(encoding='utf-8'))
        cls = next(x for x in tree.body if isinstance(x, ast.ClassDef) and x.name == 'RealtimeHardwarePassThrough')
        methods = [x for x in cls.body if isinstance(x, ast.FunctionDef) and x.name in ('_process_worker', '_submit_monitor_returns')]
        cfg = make_cfg()
        cfg.output_device = lambda name: 0
        for output in ("principal", "master2"):
            cfg.output_effects[output].update(delay=True, reverb=True, vst=False)
        scope = dict(logging=logging, StereoDelayEffect=StereoDelayEffect, effect_return_id=effect_return_id,
                     needs_effect_return=needs_effect_return, audio_config=cfg, native_fx=native_fx,
                     NativeCaptureQueue=type('NativeCaptureQueue', (), {}), input_stereo_gain=lambda a, gain: a * gain)
        exec(compile(ast.Module(body=methods, type_ignores=[]), 'main_app_worker', 'exec'), scope)
        Worker = type('Worker', (), {x.name: scope[x.name] for x in methods})
        frames, rate = 4800, 48000
        x = np.zeros((frames, 2), np.float32)
        x[150] = (.2, -.1)
        mod = S(enabled=False, rate=1, depth=0, delay=10, width=100, mix=0)
        delay = S(enabled=True, delay_left_ms=10, delay_right_ms=12, feedback=.25, mix=.4)
        processor = S(enabled=True, noise_gate=S(enabled=False, threshold_db=-35, attack_ms=1, hold_ms=10, release_ms=10, reduction_db=-60),
                      stereo_delay=delay, stereo_reverb=S(enabled=False, predelay_ms=0, decay_time=.4, damping=30, width=100, mix=70),
                      stereo_chorus=mod, stereo_flanger=mod)
        _, setup = _app_methods(cfg)
        for source in ('mic_1', 'line_1'):
            for opt_in, includes, enabled, buttons in ((False, True, True, (True, True)), (False, False, True, (True, True)),
                    (True, False, True, (True, True)), (True, False, True, (True, False)),
                    (True, False, False, (True, True)), (True, False, True, (False, False))):
                with self.subTest(source=source, solo=opt_in, includes=includes, channel_delay=enabled, monitors=buttons):
                    cfg.monitor_effect_only = {target: {source: opt_in} for target in ('monitor', 'monitor2')}
                    for target, button in zip(('monitor', 'monitor2'), buttons):
                        cfg.output_routes[target][source] = includes
                        cfg.output_effects[target].update(delay=button, reverb=False, vst=False)
                    delay.enabled = enabled
                    samples = {}
                    worker = Worker()
                    stop, event = threading.Event(), threading.Event(); event.set()
                    def submit(sid, wet, sr, dry=None, variants=None):
                        self.assertEqual(sr, rate)
                        samples[sid] = (wet, dry, variants)
                        stop.set()
                    worker.__dict__.update(_worker_stop=stop, _in_queue=deque([x]), _worker_event=event, is_active=True,
                        _in_buf_lock=threading.Lock(), live_volume=100, kind=source.split('_')[0], index=1,
                        dsp_processor=processor, use_dsp=True, _fx_chain=None, _in_sr=rate, _monitor_returns={},
                        engine=S(master_bus=S(submit_audio=submit)), source_id=source, out_dev_id=-2)
                    worker._process_worker()
                    worker._fx_chain.close()
                    wet, flat, variants = samples[source]
                    np.testing.assert_array_equal(flat, x)
                    return_id = effect_return_id(source, 'delay')
                    pure = variants['delay'] - (1 - delay.mix)*x if enabled else np.zeros_like(x)
                    self.assertEqual(return_id in samples, opt_in and enabled and any(buttons))
                    if return_id in samples:
                        np.testing.assert_allclose(samples[return_id][0], pure, atol=1e-6)
                        np.testing.assert_array_equal(samples[return_id][0][:630], 0)
                        self.assertGreater(np.max(np.abs(samples[return_id][0])), .03)
                    state = make_state()
                    state.__dict__.update(_ndriver=None, _ndriver_sig=None, _ndriver_graveyard=[], block_size=frames,
                        sample_rate=rate, _physical_queues={}, _ndriver_drain_queues={}, _npump=False,
                        recorder=None, vst_enabled=False, vst_encoders={}, vst_outputs={})
                    setup(state)
                    driver = state._ndriver
                    try:
                        for sid, (w, d, v) in samples.items():
                            driver.add_source(sid, NativeEngine._flags(sid, (), (), None))
                            layers = (w, d, v['delay'], v['reverb'], v['none']) if v else (w,)
                            for i, a in enumerate(layers):
                                driver.submit(sid, a, i)
                        out = driver.run()
                        for target, button in zip(('monitor', 'monitor2'), buttons):
                            expected = pure if opt_in and button else variants['delay'] if includes and button else x if includes else np.zeros_like(x)
                            np.testing.assert_allclose(out[target], expected, atol=1e-6, err_msg=target)
                        for target in ('master', 'encoder:1', 'principal', 'master2'):
                            np.testing.assert_allclose(out[target], wet, atol=1e-6, err_msg=target)
                    finally:
                        driver.close()
