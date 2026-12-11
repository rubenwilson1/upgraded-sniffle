"""Pure effects returns: no direct PCM, real tail, no unrelated routing."""
import sys
from pathlib import Path
import unittest
from unittest.mock import patch

import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from delay import StereoDelayEffect
from rever import StereoReverbEffect
import native_mixer


class EffectsOnlyPCM(unittest.TestCase):
    def test_builtin_effects_can_return_tail_without_direct_pcm(self):
        block = np.zeros((4800, 2), np.float32)
        block[32] = (.5, -.25)
        for fx in (StereoDelayEffect, StereoReverbEffect):
            for force_fallback in (False, True):
                with self.subTest(fx=fx.__name__, fallback=force_fallback):
                    mixed, wet = fx(), fx()
                    np.testing.assert_array_equal(wet.process(block, wet_only=True), np.zeros_like(block))
                    for effect in (mixed, wet):
                        effect.enabled = True
                        effect.mix = .47
                        if fx is StereoDelayEffect:
                            effect.delay_left_ms, effect.delay_right_ms = 25, 29
                        else:
                            effect.predelay_ms = 30
                    # Stub only the native-library handle for the fallback run.
                    with patch.object(native_mixer, '_lib', None if force_fallback else native_mixer._lib):
                        normal = mixed.process(block)
                        only = wet.process(block, wet_only=True)
                    self.assertGreater(np.max(np.abs(only)), 1e-5)
                    np.testing.assert_array_equal(only[:200], 0)
                    dry_gain = 1 - (.47 if fx is StereoDelayEffect else .47 * .35)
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
        reverb = StereoReverbEffect(rate)
        reverb.enabled = True
        reverb.predelay_ms = 30
        d = echo.process(direct, wet_only=True)
        r = reverb.process(direct, wet_only=True)
        self.assertGreater(np.max(np.abs(d)), 0)
        self.assertGreater(np.max(np.abs(r)), 0)
        air = direct + d + r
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
                        returns = {effect_return_id(sid, 'delay'): d, effect_return_id(sid, 'reverb'): r}
                        expected = (d if delay else 0) + (r if verb else 0)
                        layers = {'wet': {sid: air, **returns}, 'dry': {sid: direct},
                                  'none': {sid: direct}, 'delay': {sid: direct+d}, 'reverb': {sid: direct+r}}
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
