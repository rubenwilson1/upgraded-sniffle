import os, sys, unittest
import numpy as np
ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, ROOT)
from native_engine import NativeEngine
from native_audio.test_engine import Ref, clip

FRAMES, RATE = 512, 48000


def python_reference(wet, dry, encoder_routes, duck_sources, toks_music, toks_intro,
                     tok_active, event_active, event_source, pisador, previous, toks, duck,
                     remote_out, monitor_out, record_active, record_hook, master_hook, encoders,
                     outputs=(), variants=None, mic_open=False):
    sids = list(dict.fromkeys(list(wet) + list(dry) + [s for store in (variants or {}).values() for s in store]))
    ref = Ref(sids, duck_sources, toks_music, toks_intro, independent_cart=True)
    gains = ref.gains(pisador, previous, toks, duck)
    out = {}
    variants = variants or {}
    for name, volume, mute, preview, vmode, minus2, routes, hook in outputs:
        if minus2:
            if name in monitor_out:
                # Solo-monitor: sin volumen general, solo recorte.
                out[name] = clip(monitor_out[name].astype(np.float64), 1.0)
            continue
        if vmode == 1:
            view = dry
        elif vmode == 0:
            view = wet
        else:
            layer = {2: "delay", 3: "reverb", 4: "none"}[vmode]
            view = {**wet, **variants.get(layer, {})}
        b = ref.base(view, routes, gains, tok_active, preview, name in remote_out, event_source)
        if name in remote_out and not event_active:
            b = b + remote_out[name]
        if hook is not None:
            b = np.asarray(hook(b.copy()))
        g = 0.0 if (mic_open and mute) else volume
        out[name] = clip(b, g)
        # Monitor remoto tras el volumen general; cerrado con silenciar-con-micro.
        if name in monitor_out and not (mic_open and mute):
            out[name] = clip(out[name] + monitor_out[name], 1.0)
    base = ref.base(wet, encoder_routes, gains, tok_active, False, bool(remote_out), event_source)
    if master_hook is not None:
        base = np.asarray(master_hook(base.copy()))
    out["master"] = clip(base)
    if any(not p for _, p, _, _ in encoders):
        out["dry_mix"] = clip(ref.base(dry, encoder_routes, gains, tok_active, False, bool(remote_out), event_source))
    if record_active:
        rec = ref.base(wet, None, gains, tok_active, False, "recording" in remote_out, event_source)
        if "recording" in remote_out and not event_active:
            rec = rec + remote_out["recording"]
        if record_hook is not None:
            rec = np.asarray(record_hook(rec.copy()))
        rec = clip(rec)
        if "recording" in monitor_out:
            rec = clip(rec + monitor_out["recording"], 1.0)
        out["recording"] = rec
    for name, processed, mode, hook in encoders:
        view = wet if processed else dry
        b = ref.base(view, encoder_routes, gains, tok_active, False, name in remote_out, event_source)
        remote = None if event_active else remote_out.get(name)
        manual = monitor_out.get(name)
        if mode == 0:
            if remote is not None:
                b = b + remote
            if hook is not None:
                b = np.asarray(hook(b.copy()))
            b = clip(b)
        else:
            if hook is not None:
                b = np.asarray(hook(b.copy()))
            if remote is not None:
                b = b + remote
            b = clip(b)
        # El monitor manual se suma tras la cadena, sin volumen general.
        if manual is not None:
            b = clip(b + manual, 1.0)
        out[name] = b
    return out


class HookParity(unittest.TestCase):
    def setUp(self):
        self.eng = NativeEngine.open(FRAMES, RATE)
        if self.eng is None:
            raise unittest.SkipTest("sin biblioteca nativa")

    def test_cycles(self):
        rng = np.random.default_rng(77)
        pool = ["deck_1_Principal", "deck_5_Principal B", "deck_2_Sintonías", "deck_3_Auxiliar",
                "mic_1", "mic_2", "line_1", "relay", "preview", "hora"]
        for case in range(30):
            sids = [s for s in pool if rng.random() < .8]
            if not sids:
                continue
            duck_sources = {s for s in sids if rng.random() < .4}
            toks_music = {s for s in sids if rng.random() < .4}
            toks_intro = rng.choice(sids) if rng.random() < .5 else None
            wet = {s: rng.standard_normal((FRAMES, 2)).astype(np.float32) * .3 for s in sids if rng.random() < .9}
            dry = {s: rng.standard_normal((FRAMES, 2)).astype(np.float32) * .3 for s in sids if rng.random() < .9}
            encoder_routes = {s: bool(rng.random() < .6) for s in sids if s.startswith(("mic_", "line_")) and rng.random() < .8}
            names = ["encoder:1", "encoder:2", "encoder:3"]
            remote_out = {n: rng.standard_normal((FRAMES, 2)).astype(np.float32) * .2
                          for n in names + ["recording"] if rng.random() < .5}
            monitor_out = {n: rng.standard_normal((FRAMES, 2)).astype(np.float32) * .2
                           for n in names + ["recording"] if rng.random() < .5}
            hook = (lambda b: b * .5 + .05) if rng.random() < .5 else None
            hook2 = (lambda b: b * .25 - .01) if rng.random() < .5 else None
            record_active = bool(rng.random() < .7)
            encoders = []
            for n in names:
                if rng.random() < .7:
                    processed = bool(rng.random() < .6)
                    mode = 0 if (processed and rng.random() < .5) else 1
                    h = (hook if mode == 0 else hook2) if processed else None
                    encoders.append((n, processed, mode, h))
            variants = {}
            for layer in ("delay", "reverb", "none"):
                if rng.random() < .7:
                    variants[layer] = {s: rng.standard_normal((FRAMES, 2)).astype(np.float32) * .3
                                       for s in sids if rng.random() < .6}
            out_names = ["principal", "monitor", "aux1"]
            remote_out.update({n: rng.standard_normal((FRAMES, 2)).astype(np.float32) * .2
                               for n in out_names if rng.random() < .5})
            monitor_out.update({n: rng.standard_normal((FRAMES, 2)).astype(np.float32) * .2
                                for n in out_names if rng.random() < .5})
            outputs = []
            for n in out_names:
                vmode = int(rng.integers(0, 5))
                minus2 = n == "aux1" and rng.random() < .5
                outputs.append((n, float(rng.uniform(0, 1)), bool(rng.random() < .5),
                                n == "monitor", vmode, minus2,
                                {s: bool(rng.random() < .7) for s in sids if rng.random() < .7},
                                hook if rng.random() < .4 and not minus2 else None))
            mic_open = bool(rng.random() < .4)
            kw = dict(outputs=outputs, variants=variants, mic_open=mic_open,
                      duck_sources=duck_sources, toks_music_sources=toks_music, toks_intro_source=toks_intro,
                      tok_active=bool(rng.random() < .3), event_active=bool(rng.random() < .3),
                      event_source=(rng.choice(sids) if rng.random() < .4 else None),
                      pisador_duck=float(rng.uniform(.2, 1)), previous_gain=float(rng.uniform(.2, 1)),
                      toks_gain=float(rng.uniform(.2, 1)),
                      duck_gain=(rng.uniform(0, 1, (FRAMES, 1)).astype(np.float32) if rng.random() < .5
                                 else float(rng.uniform(.2, 1))),
                      remote_outputs=remote_out, monitor_remote_outputs=monitor_out,
                      record_active=record_active,
                      record_hook=hook2 if record_active and rng.random() < .5 else None,
                      master_hook=hook if rng.random() < .6 else None,
                      encoders=encoders)
            got = self.eng.cycle(wet, dry, encoder_routes, **kw)
            exp = python_reference(wet, dry, encoder_routes, duck_sources, toks_music, toks_intro,
                                   kw["tok_active"], kw["event_active"], kw["event_source"],
                                   kw["pisador_duck"], kw["previous_gain"], kw["toks_gain"], kw["duck_gain"],
                                   remote_out, monitor_out, record_active, kw["record_hook"],
                                   kw["master_hook"], encoders, outputs=outputs, variants=variants,
                                   mic_open=mic_open)
            self.assertEqual(set(got), set(exp), f"claves {case}: {set(got)} vs {set(exp)}")
            for k in exp:
                np.testing.assert_allclose(got[k], exp[k], atol=1e-5, err_msg=f"{case}/{k}")

    def test_remote_take_leaves_independent_cart_on_encoder_with_opt_in_duck(self):
        principal = "deck_1_Principal"
        cart = "deck_2_Sintonías"
        blocks = {principal: np.full((FRAMES, 2), .30, dtype=np.float32),
                  cart: np.full((FRAMES, 2), .20, dtype=np.float32)}
        remote = np.full((FRAMES, 2), .10, dtype=np.float32)
        for following, expected in [(False, .30), (True, .18)]:
            out = self.eng.cycle(blocks, blocks, None,
                duck_sources={principal, cart} if following else {principal},
                toks_music_sources=set(), toks_intro_source=None, tok_active=False,
                event_active=False, event_source=None, pisador_duck=.2, previous_gain=.5,
                toks_gain=1., duck_gain=.4, remote_outputs={"encoder:1": remote},
                monitor_remote_outputs={}, record_active=False, record_hook=None,
                master_hook=None, encoders=[("encoder:1", True, 0, None)])
            np.testing.assert_allclose(out["encoder:1"], expected, atol=1e-6)

    def test_plain_recording_uses_dry_layer(self):
        wet = {"hora": np.full((FRAMES, 2), 0.5, dtype=np.float32)}
        dry = {"hora": np.full((FRAMES, 2), 0.25, dtype=np.float32)}
        kw = dict(duck_sources=set(), toks_music_sources=set(), toks_intro_source=None,
                  tok_active=False, event_active=False, event_source=None, pisador_duck=1.0,
                  previous_gain=1.0, toks_gain=1.0, duck_gain=1.0, remote_outputs={},
                  monitor_remote_outputs={}, record_active=True, record_hook=None,
                  master_hook=None, encoders=[])
        processed = self.eng.cycle(wet, dry, {}, record_processed=True, **kw)
        plain = self.eng.cycle(wet, dry, {}, record_processed=False, **kw)
        np.testing.assert_allclose(processed["recording"], 0.5, atol=1e-5)
        np.testing.assert_allclose(plain["recording"], 0.25, atol=1e-5)

    def test_hook_failure_falls_back(self):
        wet = {"hora": np.zeros((FRAMES, 2), dtype=np.float32)}
        def bad(b):
            raise RuntimeError("fallo VST simulado")
        with self.assertRaises(RuntimeError):
            self.eng.cycle(wet, {}, {}, duck_sources=set(), toks_music_sources=set(),
                           toks_intro_source=None, tok_active=False, event_active=False,
                           event_source=None, pisador_duck=1.0, previous_gain=1.0, toks_gain=1.0,
                           duck_gain=1.0, remote_outputs={}, monitor_remote_outputs={},
                           record_active=False, record_hook=None, master_hook=bad, encoders=[])


if __name__ == "__main__":
    unittest.main()
