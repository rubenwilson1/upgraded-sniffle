"""Headphones keep the manual return without duplicating the same receiver."""
import unittest

import numpy as np

from native_cycle import KIND_ENCODER, KIND_PHYSICAL, KIND_RECORD, NativeCycleDriver
from native_remote import NativeRemoteMix
from remote_audio import RemoteAudioRouter

FRAMES, RATE = 480, 48000
ALL = ('monitor', 'monitor2', 'principal', 'master2', 'encoder:lab', 'recording')


def receivers():
    router = RemoteAudioRouter()
    for rc in router.receivers[:2]:
        rc.enabled = rc.automatic_active = True
        rc.muted = False
        rc.volume = 1.0
        rc.buffer_ms = 50
    return router.receivers


class TestRemoteMonitorSingleCopy(unittest.TestCase):
    def test_cycle_headphones_keep_one_copy_and_other_receivers(self):
        driver = NativeCycleDriver.open(FRAMES, RATE)
        if driver is None:
            self.skipTest('native cycle unavailable')
        self.addCleanup(driver.close)
        for name in ALL:
            kind = KIND_ENCODER if name.startswith('encoder:') else KIND_RECORD if name == 'recording' else KIND_PHYSICAL
            driver.add_dest(name, kind, volume=.5 if name.startswith('monitor') else 1.)
        remote = receivers()
        remote[0].monitor_destinations = set(ALL)
        for i, rc in enumerate(remote[:2]):
            driver.receiver_config(i, rc, rc.monitor_destinations)
        first = np.full((FRAMES, 2), .1, dtype=np.float32)
        second = np.full_like(first, .22)
        mask = driver.mask_of(ALL)

        def render(slots=(), active=False):
            for _ in range(12):
                driver.receiver_receive(0, first)
                driver.receiver_receive(1, second)
                out = driver.run(auto_mask=mask, slot_order=slots, event_active=active)
            return {name: float(out[name][0, 0]) for name in ALL}

        plain = render()
        enabled = render((0,))
        self.assertAlmostEqual(plain['monitor'], .16)
        self.assertAlmostEqual(enabled['monitor'], .16)  # both receivers at programme volume; no extra manual copy
        self.assertAlmostEqual(enabled['monitor2'], plain['monitor2'])
        for name in ALL[2:]:
            self.assertAlmostEqual(plain[name], .32)
            self.assertAlmostEqual(enabled[name], .42)
        self.assertAlmostEqual(render((0,), active=True)['monitor'], .1)
        driver.set_dest_level('monitor', 0., False)  # Ctrl+M
        self.assertAlmostEqual(render((0,))['monitor'], .1)
        self.assertAlmostEqual(render()['monitor'], 0.)

    def test_split_native_preserves_programme_presence_and_advertising_block(self):
        mixer = NativeRemoteMix.open(FRAMES, RATE)
        if mixer is None:
            self.skipTest('native remote mixer unavailable')
        self.addCleanup(mixer.close)
        remote = receivers()
        remote[0].monitor_destinations = {'monitor', 'monitor2', 'principal', 'encoder:lab'}
        block = np.full((FRAMES, 2), .1, dtype=np.float32)
        automatic = set(ALL)

        def mix(prefade, blocked=(), event_active=False, listeners=('monitor', 'monitor2')):
            return mixer.route_and_monitor({'remote:1': block}, prefade, remote, automatic,
                                           1., {}, 0., (0,), event_active, RATE,
                                           blocked_monitors=blocked, programme_listeners=listeners)

        programme, manual = mix({'remote:1': block})
        self.assertEqual(set(programme), automatic)
        self.assertEqual(set(manual), {'principal', 'encoder:lab'})
        for name in automatic:
            np.testing.assert_array_equal(programme[name], block)
        _, manual = mix({'remote:1': block}, ('monitor2',), event_active=True)
        self.assertEqual(set(manual), {'monitor', 'principal', 'encoder:lab'})
        _, manual = mix({'remote:1': block}, listeners=('monitor2',))  # Ctrl+M on Monitor 1
        self.assertEqual(set(manual), {'monitor', 'principal', 'encoder:lab'})
        remote[0].muted = True  # manual-only return regardless of available programme output
        programme, manual = mix({'remote:1': block})
        self.assertEqual(programme, {})
        self.assertEqual(set(manual), {'monitor', 'monitor2', 'principal', 'encoder:lab'})
