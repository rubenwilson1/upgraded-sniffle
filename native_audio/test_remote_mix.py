import ctypes, os, sys, unittest
import numpy as np
ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, ROOT)
import native_mixer
from native_mixer import (scale_audio, scale_envelope, mix_add, mix_programme,
                          transition_envelope, remote_fade, resample_stereo,
                          remote_jitter_plan, sanitize_clip_inplace)


def load():
    for p in (os.path.join(ROOT, "libsrb_audio.so"), os.path.join(ROOT, "native_audio", "libsrb_audio.so"), os.path.join(ROOT, "srb_audio.dll")):
        if os.path.exists(p):
            return ctypes.CDLL(p)
    raise unittest.SkipTest("sin biblioteca nativa")


F = ctypes.POINTER(ctypes.c_float)
SZ = ctypes.c_size_t
D = ctypes.c_double
I = ctypes.c_int32
U64 = ctypes.c_uint64
V = ctypes.c_void_p


class Cfg(ctypes.Structure):
    _fields_ = [("enabled", I), ("muted", I), ("automatic_active", I), ("volume", D),
                ("monitor_mask", U64), ("has_envelope", I), ("env_elapsed", D),
                ("env_duration", D), ("env_entering", I)]


class Src(ctypes.Structure):
    _fields_ = [("primed", I), ("has_last", I), ("last", ctypes.c_float * 2)]


def lib():
    l = load()
    if not hasattr(l, "srb_rm_create"):
        raise unittest.SkipTest("sin srb_rm")
    l.srb_rm_create.restype = V
    l.srb_rm_create.argtypes = [SZ, ctypes.c_int]
    l.srb_rm_destroy.argtypes = [V]
    l.srb_rm_route.argtypes = [V, ctypes.POINTER(Cfg), ctypes.c_int,
                               ctypes.POINTER(F), U64, D, D,
                               ctypes.POINTER(U64), ctypes.POINTER(F), ctypes.c_int]
    l.srb_rm_monitor.argtypes = [V, ctypes.POINTER(Cfg), ctypes.POINTER(F),
                                 ctypes.POINTER(ctypes.c_int), ctypes.c_int,
                                 ctypes.POINTER(U64), ctypes.c_int,
                                 ctypes.POINTER(F), ctypes.c_int]
    l.srb_rm_server.argtypes = [F, ctypes.POINTER(F), ctypes.POINTER(F), F, ctypes.c_int, SZ]
    l.srb_rm_remote_plan.argtypes = [ctypes.POINTER(Src), SZ, SZ, SZ, ctypes.POINTER(SZ)]
    l.srb_rm_remote_plan.restype = ctypes.c_int
    l.srb_rm_remote_block.argtypes = [ctypes.POINTER(Src), F, SZ, F, SZ, D]
    l.srb_rm_remote_gap.argtypes = [ctypes.POINTER(Src), F, SZ, D]
    l.srb_rm_remote_gap.restype = ctypes.c_int
    return l


def fptr(arr):
    return arr.ctypes.data_as(F)


def ref_cycle(cfgs, blocks, auto_dests, toks_gain, rate, frames, slot_order, event_active, ndest):
    """Replica el tramo remoto del bucle de main_app con los mismos kernels."""
    remote_outputs, routed = {}, [set() for _ in cfgs]
    for i, c in enumerate(cfgs):
        block = blocks[i]
        if block is None or not c["enabled"] or c["muted"]:
            continue
        dests = sorted(auto_dests) if c["automatic_active"] else []
        if not dests:
            continue
        volume = max(0.0, min(1.0, float(c["volume"])))
        gain = None
        if c["has_envelope"]:
            gain = transition_envelope(frames, c["env_elapsed"], c["env_duration"], rate, c["env_entering"])
        base = block.copy() if volume == 1.0 else scale_audio(block, volume)
        for d in dests:
            r = base if toks_gain == 1.0 else scale_audio(base, toks_gain)
            if gain is not None:
                if d in remote_outputs:
                    mix_add(remote_outputs[d], r, gain)
                else:
                    remote_outputs[d] = scale_envelope(r, gain)
            elif d in remote_outputs:
                mix_add(remote_outputs[d], r, 1.0)
            else:
                remote_outputs[d] = r.copy()
            routed[i].add(d)
    monitor = {}
    for i in slot_order:
        block = blocks[i]
        c = cfgs[i]
        if block is None or not c["enabled"] or not c["monitor"]:
            continue
        scaled = scale_audio(block, float(c["volume"]))
        for d in sorted(c["monitor"]):
            # Sin regla anti-doble: el monitor suena aunque el receptor ya
            # suene en ese destino (pedido de Ruben, dic 2026).
            if d in monitor:
                mix_add(monitor[d], scaled, 1.0)
            else:
                monitor[d] = scaled.copy()
    ro = [remote_outputs.get(d) for d in range(ndest)]
    mo = [monitor.get(d) for d in range(ndest)]
    return ro, mo


class RouteMonitor(unittest.TestCase):
    def test_parity(self):
        l = lib()
        rng = np.random.default_rng(7)
        frames, rate, ndest, nrcv = 512, 48000, 6, 10
        for case in range(40):
            h = l.srb_rm_create(frames, ndest)
            try:
                cfgs = []
                for _ in range(nrcv):
                    cfgs.append({
                        "enabled": bool(rng.random() < .8), "muted": bool(rng.random() < .3),
                        "automatic_active": bool(rng.random() < .7),
                        "volume": float(rng.uniform(-0.2, 1.4)),
                        "monitor": {int(x) for x in rng.choice(ndest, size=rng.integers(0, 3), replace=False)},
                        "has_envelope": bool(rng.random() < .4),
                        "env_elapsed": float(rng.uniform(0, .2)), "env_duration": float(rng.uniform(.001, .3)),
                        "env_entering": bool(rng.random() < .5),
                    })
                auto_dests = {int(x) for x in rng.choice(ndest, size=rng.integers(0, ndest + 1), replace=False)}
                blocks = [None if rng.random() < .25 else rng.standard_normal((frames, 2)).astype(np.float32)
                          for _ in range(nrcv)]
                toks = float(rng.choice([1.0, 1.0, 0.5, 0.0]))
                event_active = bool(rng.random() < .3)
                slot_order = list(rng.permutation(nrcv))[:int(rng.integers(0, nrcv + 1))]
                ro_ref, mo_ref = ref_cycle(cfgs, blocks, auto_dests, toks, rate, frames, slot_order, event_active, ndest)
                carr = (Cfg * nrcv)()
                for i, c in enumerate(cfgs):
                    mm = 0
                    for d in c["monitor"]:
                        mm |= 1 << d
                    carr[i] = Cfg(c["enabled"], c["muted"], c["automatic_active"], c["volume"], mm,
                                  c["has_envelope"], c["env_elapsed"], c["env_duration"], c["env_entering"])
                barr = (F * nrcv)(*[fptr(b) if b is not None else F() for b in blocks])
                amask = 0
                for d in auto_dests:
                    amask |= 1 << d
                rmasks = (U64 * nrcv)()
                acc = [np.zeros((frames, 2), np.float32) for _ in range(ndest)]
                aarr = (F * ndest)(*[fptr(a) for a in acc])
                l.srb_rm_route(h, carr, nrcv, barr, amask, toks, rate, rmasks, aarr, ndest)
                mon = [np.zeros((frames, 2), np.float32) for _ in range(ndest)]
                marr = (F * ndest)(*[fptr(a) for a in mon])
                sarr = (ctypes.c_int * len(slot_order))(*slot_order)
                l.srb_rm_monitor(h, carr, barr, sarr, len(slot_order), rmasks, int(event_active), marr, ndest)
                for i, c in enumerate(cfgs):
                    exp = 0
                    if blocks[i] is not None and c["enabled"] and not c["muted"] and c["automatic_active"]:
                        for d in auto_dests:
                            exp |= 1 << d
                    self.assertEqual(rmasks[i], exp, f"mask {case}/{i}")
                for d in range(ndest):
                    if ro_ref[d] is None:
                        self.assertFalse(np.any(acc[d]), f"remoto vacío {case}/{d}")
                    else:
                        np.testing.assert_allclose(acc[d], ro_ref[d], atol=1e-6, err_msg=f"remoto {case}/{d}")
                    if mo_ref[d] is None:
                        self.assertFalse(np.any(mon[d]), f"monitor vacío {case}/{d}")
                    else:
                        np.testing.assert_allclose(mon[d], mo_ref[d], atol=1e-6, err_msg=f"monitor {case}/{d}")
            finally:
                l.srb_rm_destroy(h)


class Server(unittest.TestCase):
    def test_parity(self):
        l = lib()
        rng = np.random.default_rng(13)
        frames = 512
        for case in range(30):
            n = int(rng.integers(0, 8))
            blocks = [(rng.standard_normal((frames, 2)) * rng.choice([.1, .5, 1.5])).astype(np.float32)
                      for _ in range(n)]
            use_env = [bool(rng.random() < .3) for _ in range(n)]
            envs = [np.clip(rng.standard_normal((frames, 1)), -2, 2).astype(np.float32) if e else None
                    for e in use_env]
            gains = [float(rng.uniform(-1.5, 1.5)) for _ in range(n)]
            ref = np.zeros((frames, 2), np.float32)
            for b, e, g in zip(blocks, envs, gains):
                if e is not None:
                    mix_add(ref, b, e)
                else:
                    tmp = scale_audio(b, g)
                    mix_add(ref, tmp, 1.0)
            sanitize_clip_inplace(ref)
            out = np.zeros((frames, 2), np.float32)
            barr = (F * max(1, n))(*[fptr(b) for b in blocks] or [F()])
            earr = (F * max(1, n))(*[fptr(e) if e is not None else F() for e in envs] or [F()])
            garr = (ctypes.c_float * max(1, n))(*gains or [0.0])
            l.srb_rm_server(fptr(out), barr, earr, garr, n, frames)
            np.testing.assert_allclose(out, ref, atol=1e-6, err_msg=f"servidor {case}")


class RefSrc:
    def __init__(self):
        self.primed = False
        self.has_last = False
        self.last = None


def ref_block(st, raw, count, block, rate):
    out = resample_stereo(raw, block) if count != block else raw.copy()
    if not st.has_last:
        n = min(block, max(1, rate // 200))
        remote_fade(out, n)
    st.last = out[-1].copy()
    st.has_last = True
    return out


class Jitter(unittest.TestCase):
    def test_parity(self):
        l = lib()
        rng = np.random.default_rng(23)
        block, rate = 512, 48000
        target = block * 4 + rate * 150 // 1000
        for case in range(30):
            st = Src()
            ref = RefSrc()
            available = int(rng.integers(0, 20000))
            for step in range(30):
                c_count = SZ()
                status_c = l.srb_rm_remote_plan(ctypes.byref(st), available, target, block, ctypes.byref(c_count))
                status_r, count_r = remote_jitter_plan(available, target, block, ref.primed)
                if status_r > 0:
                    ref.primed = True
                elif status_r < 0:
                    ref.primed = False
                self.assertEqual(status_c, status_r, f"plan {case}/{step}")
                if status_r == 0:
                    continue
                if status_r < 0:
                    out_c = np.empty((block, 2), np.float32)
                    ok_c = l.srb_rm_remote_gap(ctypes.byref(st), fptr(out_c), block, rate)
                    if ref.has_last:
                        out_r = np.zeros((block, 2), np.float32)
                        n = min(block, max(1, rate // 200))
                        remote_fade(out_r, n, ref.last)
                        ref.primed = False
                        ref.has_last = False
                        self.assertEqual(ok_c, 1)
                        np.testing.assert_allclose(out_c, out_r, atol=1e-6, err_msg=f"gap {case}/{step}")
                    else:
                        self.assertEqual(ok_c, 0, f"gap vacío {case}/{step}")
                    available = int(rng.integers(0, 20000))
                    continue
                self.assertEqual(c_count.value, count_r, f"count {case}/{step}")
                raw = rng.standard_normal((count_r, 2)).astype(np.float32)
                out_c = np.empty((block, 2), np.float32)
                l.srb_rm_remote_block(ctypes.byref(st), fptr(raw), count_r, fptr(out_c), block, rate)
                out_r = ref_block(ref, raw, count_r, block, rate)
                np.testing.assert_allclose(out_c, out_r, atol=1e-6, err_msg=f"block {case}/{step}")
                self.assertEqual(bool(st.has_last), ref.has_last)
                self.assertAlmostEqual(st.last[0], float(ref.last[0]), places=6)
                self.assertAlmostEqual(st.last[1], float(ref.last[1]), places=6)
                available = max(0, available - count_r + int(rng.integers(0, 3000)))


if __name__ == "__main__":
    unittest.main()
