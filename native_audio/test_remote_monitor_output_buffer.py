"""Manual remote monitoring and automatic air routing keep separate buffer stages."""
import unittest

import numpy as np

from native_audio import test_all_outputs_device_buffer as buffer_tests
from native_cycle import KIND_PHYSICAL, NativeCycleDriver
from remote_audio import RemoteAudioRouter


class RemoteMonitorOutputBufferTest(unittest.TestCase):
    def test_automatic_remote_stays_200_ms_while_monitor_output_uses_local_buffer(self):
        frames, rate = 1024, 44100
        router = RemoteAudioRouter()
        receiver = router.receivers[0]
        receiver.enabled = True
        receiver.muted = False
        receiver.automatic_active = True
        receiver.monitor_destinations = {"monitor"}
        self.assertEqual(receiver.buffer_ms, 200)

        drv = NativeCycleDriver.open(frames, rate)
        if drv is None:
            self.skipTest("biblioteca nativa no disponible")
        self.addCleanup(drv.close)
        drv.add_dest("principal", KIND_PHYSICAL)
        drv.add_dest("monitor", KIND_PHYSICAL)
        drv.receiver_config(0, receiver, ["monitor"])

        block = np.full((frames, 2), .4, dtype=np.float32)
        automatic_peaks = []
        monitor_peaks = []
        ticks = (rate * 200 // 1000 + frames - 1) // frames
        for _ in range(ticks + 1):
            drv.receiver_receive(0, block)
            out = drv.run(auto_mask=drv.mask_of(["principal"]), slot_order=(0,))
            automatic_peaks.append(float(np.abs(out["principal"]).max()))
            monitor_peaks.append(float(np.abs(out["monitor"]).max()))

        # One shared 200 ms receive queue primes both routes in the same cycle;
        # monitoring does not move the automatic route to a larger target.
        first_automatic = next(i for i, peak in enumerate(automatic_peaks) if peak > 0.01)
        first_monitor = next(i for i, peak in enumerate(monitor_peaks) if peak > 0.01)
        self.assertEqual(first_automatic, ticks - 1)
        self.assertEqual(first_automatic, first_monitor)

        # After that fixed receive stage, each physical output owns the local setting.
        outputs = buffer_tests.AllOutputsDeviceBufferTest()
        for name in ("principal", "monitor"):
            first_signal, streams, latency = outputs.output_state(False, name, 50)
            self.assertEqual((first_signal, streams, latency), (3, 1, "low"))
