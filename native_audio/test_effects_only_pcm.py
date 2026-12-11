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

    def test_modulation_returns_are_independent_of_delay_and_reverb(self):
        import ast
        from types import SimpleNamespace as NS
        from monitor_effects import MONITORS, MONITOR_RETURNS, routes_for_output, needs_effect_return, effect_return_id
        from native_audio.test_native_bus import make_cfg, make_state
        from native_bus import NativeBus
        from native_cycle import NativeCycleDriver, KIND_PHYSICAL, KIND_ENCODER
        from native_engine import NativeEngine
        from native_mixer import NativeBusQueue, scale_audio, modulated_delay, modulated_delay_ring
        from gate import NoiseGateEffect

        tree = ast.parse(Path(__file__).resolve().parents[1].joinpath('main_app.py').read_text(encoding='utf-8'))
        keep = {'StereoChorusEffect', 'StereoFlangerEffect'}
        nodes = [node for node in tree.body if isinstance(node, ast.ClassDef) and node.name in keep]
        cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == 'RealtimeHardwarePassThrough')
        nodes.append(next(node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == '_submit_monitor_returns'))
        cfg = make_cfg()
        cfg.output_device = lambda name: 0
        scope = dict(globals(), audio_config=cfg, NoiseGateEffect=NoiseGateEffect,
                     effect_return_id=effect_return_id, needs_effect_return=needs_effect_return,
                     scale_audio=scale_audio, modulated_delay=modulated_delay, modulated_delay_ring=modulated_delay_ring,
                     ensure_stereo_float32=lambda x: np.ascontiguousarray(x, dtype=np.float32))
        exec(compile(ast.Module(body=nodes, type_ignores=[]), 'main_app_extract', 'exec'), scope)
        frames, rate = 4096, 44100
        direct = np.zeros((frames, 2), np.float32)
        direct[16] = .2
        if native_mixer._lib is None:
            self.skipTest('requires native mixer')
        enabled_sets = [{effect} for effect in MONITOR_RETURNS] + [set(), {'chorus','flanger'}, set(MONITOR_RETURNS)]
        for source in ('mic_1', 'line_1'):
            for destination in MONITORS:
                other = next(m for m in MONITORS if m != destination)
                cfg.monitor_effect_only = {destination: {source: True}}
                cfg.output_effects[other].update(delay=False, reverb=False)
                components = {}
                for selected in enabled_sets:
                    with self.subTest(source=source, destination=destination, selected=sorted(selected)):
                        cfg.output_effects[destination].update({key:key in selected for key in MONITOR_RETURNS})
                        effects = dict(delay=StereoDelayEffect(rate), reverb=StereoReverbEffect(rate),
                                       chorus=scope['StereoChorusEffect'](rate), flanger=scope['StereoFlangerEffect'](rate))
                        for effect in effects.values():
                            effect.enabled = True
                        for key in ('delay','reverb'):
                            if key == 'delay': effects[key].delay_left_ms = effects[key].delay_right_ms = 25
                            else: effects[key].predelay_ms = 30
                        gate = NoiseGateEffect(rate); gate.enabled = False
                        processor = NS(noise_gate=gate, **{'stereo_'+k: v for k,v in effects.items()})
                        state = NS(_monitor_returns={}, _monitor_return_gate=None, _in_sr=rate, source_id=source, dsp_processor=processor)
                        captured = {}
                        scope['_submit_monitor_returns'](state, NS(submit_audio=lambda sid,x,sr: captured.update({sid:x})), direct, True)
                        self.assertEqual(set(captured), {effect_return_id(source,k) for k in selected})
                        arr = np.zeros_like(direct)
                        for k in selected:
                            wave = captured[effect_return_id(source, k)]
                            self.assertGreater(float(np.max(np.abs(wave))), 1e-6)
                            np.testing.assert_array_equal(wave[:30], 0)
                            if len(selected) == 1: components[k] = wave
                            else: np.testing.assert_array_equal(wave, components[k])
                            arr += components[k]
                        drv = NativeCycleDriver.open(frames, rate)
                        self.assertIsNotNone(drv)
                        buf = NativeBusQueue(native_mixer._lib, frames, 3)
                        fallback = NativeBus.open(frames, rate, cfg.output_routes)
                        self.assertIsNotNone(fallback)
                        try:
                            for target in MONITORS:
                                drv.add_dest(target, KIND_PHYSICAL, preview=True, routes=routes_for_output(cfg,target))
                            drv.add_dest('encoder:1', KIND_ENCODER, routes={source:True})
                            drv.attach_output(destination, buf)
                            normal = effects['flanger'].process(effects['chorus'].process(direct))
                            self.assertFalse(np.array_equal(normal, direct))
                            for sid,wave in {source:normal, **captured}.items():
                                drv.add_source(sid, NativeEngine._flags(sid, (), (), None))
                                drv.submit(sid,wave)
                                fallback.submit('wet',sid,wave)
                            out = drv.run()
                            fallback.sync(cfg,make_state()); fallback.step()
                            np.testing.assert_allclose(buf.get(timeout=.5),arr,atol=1e-6)
                            np.testing.assert_allclose(fallback.pull(destination),arr,atol=1e-6)
                            np.testing.assert_array_equal(out[other],normal)
                            np.testing.assert_array_equal(out['encoder:1'],normal)
                        finally:
                            drv.close(); buf.close(); fallback.close()
