"""Soak de paridad: el bucle Python (RemoteAudioRouter + composicion NumPy de referencia)
contra la cadena nativa (NativeRemoteMix + NativeEngine) durante muchos ciclos con estado
evolucionando: receptores que se activan/silencian, eventos, ducking, huecos de jitter."""
import os, sys, time, unittest
import numpy as np
ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, ROOT)
from remote_audio import RemoteAudioRouter
from native_mixer import scale_audio, scale_envelope, mix_add, transition_envelope
from native_remote import NativeRemoteMix
from native_engine import NativeEngine
from native_audio.test_native_engine import python_reference

FRAMES, RATE, CYCLES = 512, 48000, 1500
DUCK_SOURCES = ("deck_1_Principal", "deck_5_Principal B", "deck_2_Sintonías", "deck_3_Auxiliar", "relay")


def python_remote_cycle(router, remote_blocks, prefade, automatic, toks_gain, transitions, now,
                        slot_order, event_active):
    """Replica del tramo remoto del bucle con los kernels de siempre."""
    remote_outputs, routed_by_receiver = {}, {}
    for sid, block in remote_blocks.items():
        index = int(sid.split(":")[1]) - 1
        routed_by_receiver[index] = router.route_received(index, block, automatic)
        envelope = transitions.get(index)
        gain = None
        if envelope is not None and routed_by_receiver[index]:
            start, duration, entering = envelope
            gain = transition_envelope(FRAMES, now - start, duration, RATE, entering)
        for destination, routed in routed_by_receiver[index].items():
            if (destination in ("monitor", "monitor2") and index in slot_order
                    and sid in prefade and destination in router.receivers[index].monitor_destinations):
                if destination not in remote_outputs:
                    remote_outputs[destination] = np.zeros_like(routed)
                continue
            if toks_gain != 1.0:
                routed = scale_audio(routed, toks_gain)
            if gain is not None:
                if destination in remote_outputs and mix_add(remote_outputs[destination], routed, gain):
                    continue
                routed = scale_envelope(routed, gain)
            if destination in remote_outputs:
                mix_add(remote_outputs[destination], routed, 1.0)
            else:
                remote_outputs[destination] = routed
    monitor_remote_outputs = {}
    for index in slot_order:
        receiver = router.receivers[index]
        block = prefade.get(f"remote:{index+1}")
        if block is None or not receiver.enabled or not receiver.monitor_destinations:
            continue
        scaled = scale_audio(block, receiver.volume)
        for destination in receiver.monitor_destinations:
            if destination in monitor_remote_outputs:
                mix_add(monitor_remote_outputs[destination], scaled, 1.0)
            else:
                monitor_remote_outputs[destination] = scaled.copy()
    return remote_outputs, monitor_remote_outputs


class Soak(unittest.TestCase):
    def test_long_run(self):
        nrm = NativeRemoteMix.open(FRAMES, RATE)
        eng = NativeEngine.open(FRAMES, RATE)
        if nrm is None or eng is None:
            raise unittest.SkipTest("sin biblioteca nativa")
        rng = np.random.default_rng(20261205)
        router = RemoteAudioRouter()
        for _r in router.receivers:
            _r.buffer_ms = None  # objetivo antiguo (4 bloques + 150 ms)
        sids = ["deck_1_Principal", "deck_3_Auxiliar", "mic_1", "line_1", "relay", "hora"]
        out_names = ["principal", "monitor"]
        enc_names = ["encoder:1", "encoder:2"]
        encoder_routes = {"mic_1": True, "line_1": True}
        transitions = {}
        toks_music = {"deck_1_Principal", "deck_3_Auxiliar"}
        max_diff = 0.0
        for cycle in range(CYCLES):
            # Evolucion del mundo
            if cycle % 50 == 3:
                i = int(rng.integers(0, 10))
                r = router.receivers[i]
                r.enabled = bool(rng.random() < .7)
                r.muted = bool(rng.random() < .3)
                r.manual_active = not r.muted
                r.automatic_active = bool(rng.random() < .7)
                r.volume = float(rng.uniform(0, 1.3))
                r.monitor_destinations = ({o for o in out_names + enc_names + ["recording"]
                                           if rng.random() < .4})
            if cycle % 120 == 40:
                i = int(rng.integers(0, 10))
                transitions[i] = (time.monotonic(), float(rng.uniform(.02, .2)), bool(rng.random() < .5))
            transitions = {i: t for i, t in transitions.items()
                           if time.monotonic() - t[0] < t[1] * 2}
            event_active = cycle % 200 in range(60, 90)
            tok_active = cycle % 300 in range(100, 140)
            toks_gain = 0.4 if cycle % 300 in range(100, 160) else 1.0
            pisador = 0.35 if cycle % 400 in range(200, 230) else 1.0
            duck = (rng.uniform(.2, 1, (FRAMES, 1)).astype(np.float32)
                    if cycle % 3 == 0 else (0.5 if cycle % 3 == 1 else 1.0))
            # Bloques del ciclo
            wet = {s: rng.standard_normal((FRAMES, 2)).astype(np.float32) * .3 for s in sids}
            dry = {s: rng.standard_normal((FRAMES, 2)).astype(np.float32) * .3 for s in sids}
            remote_blocks, prefade = {}, {}
            for i in range(10):
                if not router.receivers[i].enabled:
                    continue
                if rng.random() < .15:
                    router.advance_missing_audio(i, FRAMES, RATE)
                    continue
                raw = rng.standard_normal((FRAMES, 2)).astype(np.float32) * rng.uniform(0, .4)
                prefade[f"remote:{i+1}"] = raw
                router.detect_silence(i, raw, RATE)
                remote_blocks[f"remote:{i+1}"] = router.apply_fade(i, raw, RATE)
            automatic = set(out_names) | set(enc_names) | {"recording"}
            now = time.monotonic()
            slot_order = tuple(range(10))
            # Python de referencia
            ro_ref, mo_ref = python_remote_cycle(router, dict(remote_blocks), prefade, automatic,
                                                 toks_gain, transitions, now, slot_order, event_active)
            # Cadena nativa remota
            ro, mo = nrm.route_and_monitor(dict(remote_blocks), prefade, router.receivers, automatic,
                                           toks_gain, transitions, now, slot_order, event_active, RATE)
            for k in set(ro_ref) | set(ro):
                d = float(np.abs(ro_ref.get(k, 0) - ro.get(k, 0)).max())
                max_diff = max(max_diff, d)
                self.assertLess(d, 1e-4, f"ciclo {cycle} remoto {k}")
            for k in set(mo_ref) | set(mo):
                d = float(np.abs(mo_ref.get(k, 0) - mo.get(k, 0)).max())
                max_diff = max(max_diff, d)
                self.assertLess(d, 1e-4, f"ciclo {cycle} monitor {k}")
            # Composicion de destinos (con la salida REMOTA DE REFERENCIA para aislar etapas)
            outputs = [("principal", 0.8, False, False, 0, False,
                        {"mic_1": True, "line_1": True, "deck_1_Principal": True,
                         "deck_3_Auxiliar": True, "relay": True, "hora": True}, None),
                       ("monitor", 0.6, True, True, 0, False, None, None)]
            encoders = [(n, True, 1, None) for n in enc_names]
            got = eng.cycle(wet, dry, encoder_routes,
                            duck_sources=DUCK_SOURCES, toks_music_sources=toks_music,
                            toks_intro_source=None, tok_active=tok_active, event_active=event_active,
                            event_source="deck_1_Principal" if event_active else None,
                            pisador_duck=pisador, previous_gain=1.0, toks_gain=toks_gain,
                            duck_gain=duck, remote_outputs=ro_ref, monitor_remote_outputs=mo_ref,
                            record_active=True, record_hook=None, master_hook=None,
                            encoders=encoders, outputs=outputs, mic_open=cycle % 7 == 0)
            exp = python_reference(wet, dry, encoder_routes, DUCK_SOURCES, toks_music, None,
                                   tok_active, event_active,
                                   "deck_1_Principal" if event_active else None,
                                   pisador, 1.0, toks_gain, duck, ro_ref, mo_ref,
                                   True, None, None, encoders, outputs=outputs,
                                   mic_open=cycle % 7 == 0)
            for k in exp:
                d = float(np.abs(got[k] - exp[k]).max())
                max_diff = max(max_diff, d)
                self.assertLess(d, 1e-4, f"ciclo {cycle} destino {k}")
        nrm.close()
        print(f"\n[soak] {CYCLES} ciclos, diferencia maxima: {max_diff:.3e}")


if __name__ == "__main__":
    unittest.main()
