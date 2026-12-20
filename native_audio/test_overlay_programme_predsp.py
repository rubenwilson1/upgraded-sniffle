"""Apply only the optional programme envelope before the destination DSP."""
import ctypes as c
from unittest import TestCase

import numpy as np
from native_engine import F_LOCAL, F_PREVIEW, F_RELAY, NativeEngine, _F


class OverlayProgramme(TestCase):
    def test_pre_dsp_with_relay_remote_events_and_private_monitor(self):
        n = 32
        driver = NativeEngine.open(n, 44100)
        self.assertIsNotNone(driver)
        l = driver._l
        l.srb_eng_set_overlay_programme.argtypes = [c.c_void_p, c.c_int, _F]
        l.srb_eng_set_overlay_programme.restype = None
        eng = l.srb_eng_create(n)
        self.assertTrue(eng)
        blocks = [np.full((n, 2), value, dtype=np.float32) for value in (.10, .08, .04, .03, .02, .015, .01)]
        local, relay, pips, remote, monitor, ad, preview = blocks
        env = np.linspace(1, .4, n, dtype=np.float32)
        try:
            sources = [l.srb_eng_add_source(eng, k, f) for k, f in (
                (b'principal', F_LOCAL), (b'relay', F_RELAY), (b'toks', 0), (b'ad', 0), (b'preview', F_PREVIEW))]
            p = sources[2]
            dest = [l.srb_eng_add_dest(eng, k, typ, 1., 0, pre, 0, private, routes) for k, typ, pre, private, routes in (
                (b'encoder', 3, 0, 0, 1), (b'recording', 2, 0, 0, 1), (b'not-allowed', 2, 0, 0, 0),
                (b'private-monitor', 0, 1, 1, 1), (b'prelisten', 0, 1, 0, 1))]
            l.srb_eng_set_route(eng, dest[2], p, 0)
            seen = {}
            for i in dest:
                def hook(pcm, key=i):
                    seen[key] = pcm.copy()
                    return pcm * .5
                f = l.srb_eng_set_post_hook if i == dest[0] else l.srb_eng_set_hook
                f(eng, i, driver._make_hook(hook), None)
            for armed in (True, False):
                l.srb_eng_begin(eng, 0, 0, 0, 1, -1, 1, 1, 1, None, 1)
                for slot, pcm in zip(sources, (local, relay, pips, ad, preview)):
                    l.srb_eng_put(eng, slot, 0, pcm.ctypes.data_as(_F))
                if armed:
                    l.srb_eng_set_overlay_programme(eng, p, env.ctypes.data_as(_F))
                for i in dest:
                    l.srb_eng_put_remote(eng, i, remote.ctypes.data_as(_F))
                    l.srb_eng_put_monitor(eng, i, monitor.ctypes.data_as(_F))
                    l.srb_eng_finalize(eng, i, int(i == dest[0]))
                    pcm = np.empty_like(local)
                    self.assertTrue(l.srb_eng_pull(eng, i, pcm.ctypes.data_as(_F), n))
                    if i == dest[3]:
                        np.testing.assert_array_equal(pcm, monitor)
                        self.assertNotIn(i, seen)
                        continue
                    if i == dest[2]:
                        expected = local + relay + ad + remote
                    elif i == dest[4]:
                        expected = local + relay + pips + ad + preview + remote
                    else:
                        expected = (local + relay + remote) * (env[:, None] if armed else 1.) + pips + ad
                    np.testing.assert_allclose(seen[i], expected, atol=3e-8, rtol=0)
                    np.testing.assert_allclose(pcm, expected * .5 + monitor, atol=3e-8, rtol=0)
        finally:
            l.srb_eng_destroy(eng)
