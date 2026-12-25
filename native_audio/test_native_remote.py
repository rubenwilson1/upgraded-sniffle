import os, sys, time, unittest
import numpy as np
ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, ROOT)
from remote_audio import RemoteAudioRouter
from native_mixer import scale_audio, scale_envelope, mix_add, transition_envelope
try:
    from native_remote import NativeRemoteMix
except Exception:
    NativeRemoteMix = None

FRAMES, RATE = 512, 48000


def python_route_monitor(remote_blocks, prefade, router, automatic_destinations, toks_gain,
                         transitions, now, slot_order, event_active):
    """Replica del bucle Python de main_app (ruteo + monitor) con los mismos kernels."""
    remote_outputs, routed_by_receiver = {}, {}
    for sid, block in remote_blocks.items():
        index = int(sid.split(":")[1]) - 1
        routed_by_receiver[index] = router.route_received(index, block, automatic_destinations)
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
        if block is None or not receiver.enabled:
            continue
        if not receiver.monitor_destinations:
            continue
        scaled = scale_audio(block, receiver.volume)
        for destination in receiver.monitor_destinations:
            if destination in monitor_remote_outputs:
                mix_add(monitor_remote_outputs[destination], scaled, 1.0)
            else:
                monitor_remote_outputs[destination] = scaled.copy()
    return remote_outputs, monitor_remote_outputs


class Hook(unittest.TestCase):
    def setUp(self):
        if NativeRemoteMix is None:
            raise unittest.SkipTest("sin native_remote")
        self.nrm = NativeRemoteMix.open(FRAMES, RATE)
        if self.nrm is None:
            raise unittest.SkipTest("sin biblioteca nativa")

    def tearDown(self):
        if getattr(self, "nrm", None) is not None:
            self.nrm.close()

    def test_route_monitor_server(self):
        rng = np.random.default_rng(31)
        dest_pool = ["principal", "master2", "monitor", "monitor2", "recording", "encoder:1", "encoder:2"]
        for case in range(30):
            router = RemoteAudioRouter()
            for i, rc in enumerate(router.receivers):
                rc.enabled = bool(rng.random() < .8)
                rc.muted = bool(rng.random() < .3)
                rc.manual_active = not rc.muted
                rc.automatic_active = bool(rng.random() < .7)
                rc.volume = float(rng.uniform(-0.2, 1.4))
                rc.monitor_destinations = set(rng.choice(dest_pool, size=rng.integers(0, 3), replace=False))
            router.send_sources = set(rng.choice(dest_pool + ["deck_1_Principal", "remote:1", "remote:3"],
                                                 size=rng.integers(0, 5), replace=False))
            router.server_enabled = bool(rng.random() < .8)
            remote_blocks = {}
            prefade = {}
            for i in range(10):
                if rng.random() < .75:
                    prefade[f"remote:{i+1}"] = rng.standard_normal((FRAMES, 2)).astype(np.float32)
                    remote_blocks[f"remote:{i+1}"] = (prefade[f"remote:{i+1}"] * rng.uniform(0, 1)).astype(np.float32)
            automatic = set(rng.choice(dest_pool, size=rng.integers(0, 4), replace=False))
            toks = float(rng.choice([1.0, 1.0, 0.5]))
            transitions = {}
            for i in range(10):
                if rng.random() < .3:
                    transitions[i] = (time.monotonic() - rng.uniform(0, .1), float(rng.uniform(.01, .3)),
                                      bool(rng.random() < .5))
            slots = list(rng.permutation(10))[:int(rng.integers(0, 11))]
            event_active = bool(rng.random() < .3)
            now = time.monotonic()
            ro_ref, mo_ref = python_route_monitor(remote_blocks, prefade, router, automatic, toks,
                                                  transitions, now, slots, event_active)
            ro, mo = self.nrm.route_and_monitor(remote_blocks, prefade, router.receivers, automatic,
                                                toks, transitions, now, slots, event_active, RATE)
            self.assertEqual(set(ro), set(ro_ref), f"claves remoto {case}: {set(ro)} vs {set(ro_ref)}")
            self.assertEqual(set(mo), set(mo_ref), f"claves monitor {case}: {set(mo)} vs {set(mo_ref)}")
            for k in ro:
                np.testing.assert_allclose(ro[k], ro_ref[k], atol=1e-5, err_msg=f"remoto {case}/{k}")
            for k in mo:
                np.testing.assert_allclose(mo[k], mo_ref[k], atol=1e-5, err_msg=f"monitor {case}/{k}")
            # Servidor: mismas fuentes, selección de mix_for_server.
            server_sources = {k: rng.standard_normal((FRAMES, 2)).astype(np.float32)
                              for k in ("deck_1_Principal", "deck_3_Auxiliar", "encoder:1")}
            server_sources.update(remote_blocks)
            ref = router.mix_for_server(server_sources, FRAMES)
            got = self.nrm.server(server_sources, router)
            np.testing.assert_allclose(got, ref, atol=1e-5, err_msg=f"servidor {case}")


if __name__ == "__main__":
    unittest.main()
