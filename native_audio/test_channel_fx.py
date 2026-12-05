"""Paridad de la cadena de efectos de canal nativa (channel_fx.cpp) contra el
camino actual: las clases Python de gate.py / delay.py / rever.py (que usan los
kernels nativos) más copias exactas de chorus/flanger de main_app.py, en la
misma secuencia que _process_worker. La cadena C++ debe dar salidas bit a bit
idénticas, bloque a bloque y con estado."""
import sys
import types
import unittest

import numpy as np


def _stub_pyside6():
    try:
        import PySide6  # noqa: F401
        return
    except ImportError:
        pass
    qt = types.ModuleType("PySide6")
    qtcore = types.ModuleType("PySide6.QtCore")
    qtwidgets = types.ModuleType("PySide6.QtWidgets")

    class _Dummy:
        def __init__(self, *args, **kwargs):
            pass

    for name in ("QDialog", "QVBoxLayout", "QFormLayout", "QSpinBox",
                 "QDoubleSpinBox", "QCheckBox", "QDialogButtonBox", "QLabel"):
        setattr(qtwidgets, name, type(name, (_Dummy,), {}))

    class Qt:
        Horizontal = 1

    qtcore.Qt = Qt
    qt.QtCore = qtcore
    qt.QtWidgets = qtwidgets
    sys.modules.setdefault("PySide6", qt)
    sys.modules["PySide6.QtCore"] = qtcore
    sys.modules["PySide6.QtWidgets"] = qtwidgets


_stub_pyside6()
sys.path.insert(0, __file__.rsplit("/", 2)[0])

import native_fx  # noqa: E402
from gate import NoiseGateEffect  # noqa: E402
from delay import StereoDelayEffect  # noqa: E402
from rever import StereoReverbEffect  # noqa: E402
from native_mixer import modulated_delay_ring  # noqa: E402


class ModFxRef:
    """Copia exacta de StereoChorusEffect/StereoFlangerEffect de main_app.py
    (solo el camino con kernel nativo, que es el de producción)."""

    def __init__(self, seconds, sample_rate=44100):
        self.seconds = seconds
        self.sample_rate = sample_rate
        self.enabled = False
        self.rate = 0.8
        self.depth = 3.0
        self.delay = 15.0
        self.mix = 30.0
        self.width = 100.0
        self._phase = 0.0
        self._history = None
        self._cursor = 0

    def process(self, audio):
        if not self.enabled or not len(audio):
            return audio
        data = np.ascontiguousarray(audio, dtype=np.float32)
        sr = max(1, int(self.sample_rate))
        size = int(sr * self.seconds) + 4
        if self._history is None or len(self._history) != size:
            self._history = np.zeros((size, 2), dtype=np.float32)
            self._cursor = 0
        n = len(data)
        out, self._cursor = modulated_delay_ring(
            data, self._history, self._cursor, sr, self._phase,
            self.rate, self.depth, self.delay, self.width, self.mix / 100.0)
        self._phase = (self._phase + n * 2 * np.pi * self.rate / sr) % (2 * np.pi)
        return out


class ReferenceChain:
    """Replica la secuencia de _process_worker (main_app.py) con las clases
    reales: gate -> chorus -> flanger = base; delay(base) = delayed;
    solo_reverb(base), reverb(delayed); variantes."""

    def __init__(self, sample_rate=44100):
        self.sample_rate = sample_rate
        self.gate = NoiseGateEffect(sample_rate)
        self.chorus = ModFxRef(0.065, sample_rate)
        self.flanger = ModFxRef(0.025, sample_rate)
        self.delay = StereoDelayEffect(sample_rate)
        self.reverb = StereoReverbEffect(sample_rate)
        self.solo = StereoReverbEffect(44100)

    def apply(self, params):
        for name, effect in (("gate", self.gate), ("chorus", self.chorus),
                             ("flanger", self.flanger), ("delay", self.delay),
                             ("reverb", self.reverb)):
            for key, value in params.get(name, {}).items():
                setattr(effect, key, value)

    def process(self, flat):
        sr = self.sample_rate
        for effect in (self.gate, self.chorus, self.flanger, self.delay):
            effect.sample_rate = sr
        audio = flat
        base = self.gate.process(audio) if self.gate.enabled else audio
        base = self.chorus.process(base)
        base = self.flanger.process(base)
        delayed = self.delay.process(base) if self.delay.enabled else base
        if self.reverb.enabled:
            for key in ("enabled", "predelay_ms", "decay_time", "damping", "width", "mix"):
                setattr(self.solo, key, getattr(self.reverb, key))
            reverbed = self.solo.process(base)
            wet = self.reverb.process(delayed)
        else:
            reverbed = base
            wet = delayed
        return wet, base, delayed, reverbed


class ProcessorAdapter:
    """Expone los atributos que native_fx.NativeChannelChain.sync espera."""

    def __init__(self, ref):
        self.noise_gate = ref.gate
        self.stereo_chorus = ref.chorus
        self.stereo_flanger = ref.flanger
        self.stereo_delay = ref.delay
        self.stereo_reverb = ref.reverb


@unittest.skipUnless(native_fx.HAS_NATIVE, "libsrb_audio sin srb_chan_*")
class ChannelFxParityTests(unittest.TestCase):
    def run_pair(self, params, blocks, sr=44100):
        ref = ReferenceChain(sr)
        ref.apply(params)
        chain = native_fx.NativeChannelChain(sr)
        self.assertTrue(chain.available)
        chain.set_sample_rate(sr)
        self.addCleanup(chain.close)
        adapter = ProcessorAdapter(ref)
        self.assertTrue(chain.sync(adapter))
        rng = np.random.default_rng(7)
        for _ in range(blocks):
            flat = rng.standard_normal((1024, 2)).astype(np.float32) * np.float32(0.3)
            expected = ref.process(flat)
            got = chain.process(flat)
            self.assertIsNotNone(got)
            for label, want, have in zip(("wet", "none", "delay", "reverb"), expected, got):
                want = np.ascontiguousarray(want, dtype=np.float32)
                self.assertEqual(want.shape, have.shape, label)
                self.assertTrue(np.array_equal(want, have),
                                f"{label}: diferencia máxima "
                                f"{np.max(np.abs(want - have))}")
        return ref, chain

    def test_all_effects_five_blocks(self):
        self.run_pair({
            "gate": {"enabled": True, "threshold_db": -35.0},
            "chorus": {"enabled": True},
            "flanger": {"enabled": True},
            "delay": {"enabled": True},
            "reverb": {"enabled": True},
        }, 5)

    def test_gate_only(self):
        self.run_pair({"gate": {"enabled": True, "threshold_db": -20.0}}, 4)

    def test_reverb_only(self):
        self.run_pair({"reverb": {"enabled": True, "decay_time": 8.0, "mix": 0.6}}, 4)

    def test_delay_and_reverb_differ(self):
        _, chain = self.run_pair({
            "delay": {"enabled": True, "delay_left_ms": 120.0},
            "reverb": {"enabled": True},
        }, 3)
        wet, v_none, v_delay, v_reverb = chain.process(
            np.random.default_rng(5).standard_normal((512, 2)).astype(np.float32))
        # reverb de monitor procesa base; la principal, delayed
        self.assertFalse(np.array_equal(v_reverb, v_delay))

    def test_all_disabled_passthrough(self):
        ref = ReferenceChain()
        ref.apply({"gate": {"enabled": False}})
        chain = native_fx.NativeChannelChain(44100)
        self.addCleanup(chain.close)
        self.assertTrue(chain.sync(ProcessorAdapter(ref)))
        block = np.random.default_rng(3).standard_normal((512, 2)).astype(np.float32)
        for out in chain.process(block):
            self.assertTrue(np.array_equal(block, out))

    def test_reverb_disable_reenable_cycle_matches_reference(self):
        # En producción la cola de la reverb PERSISTE al desactivar/reactivar
        # (el worker nunca llama process con la reverb desactivada). La cadena
        # nativa debe reproducir ese comportamiento, no resetear.
        params = {"gate": {"enabled": False}, "reverb": {"enabled": True}}
        ref, chain = self.run_pair(params, 3)
        adapter = ProcessorAdapter(ref)
        for effect in (ref.reverb, ref.solo):
            effect.enabled = False
        chain._sig = None
        self.assertTrue(chain.sync(adapter))
        block = np.random.default_rng(11).standard_normal((512, 2)).astype(np.float32)
        for got, want in zip(chain.process(block), ref.process(block)):
            self.assertTrue(np.array_equal(np.ascontiguousarray(want, dtype=np.float32), got))
        for effect in (ref.reverb, ref.solo):
            effect.enabled = True
        chain._sig = None
        self.assertTrue(chain.sync(adapter))
        for got, want in zip(chain.process(block), ref.process(block)):
            want = np.ascontiguousarray(want, dtype=np.float32)
            self.assertTrue(np.array_equal(want, got))
        # y la cola persistió: distinto de una cadena recién creada
        fresh_ref = ReferenceChain()
        fresh_ref.apply(params)
        fresh_out = fresh_ref.process(block)
        self.assertFalse(np.array_equal(
            np.ascontiguousarray(fresh_out[0], dtype=np.float32),
            chain.process(block)[0]))

    def test_48khz(self):
        self.run_pair({
            "gate": {"enabled": True},
            "chorus": {"enabled": True, "rate": 1.7},
            "delay": {"enabled": True},
            "reverb": {"enabled": True, "predelay_ms": 80.0},
        }, 3, sr=48000)

    def test_sync_skips_unchanged(self):
        ref = ReferenceChain()
        chain = native_fx.NativeChannelChain(44100)
        self.addCleanup(chain.close)
        adapter = ProcessorAdapter(ref)
        self.assertTrue(chain.sync(adapter))
        sig = chain._sig
        self.assertTrue(chain.sync(adapter))
        self.assertIs(sig, chain._sig)

    def test_no_native_returns_none(self):
        chain = native_fx.NativeChannelChain.__new__(native_fx.NativeChannelChain)
        chain._handle = None
        chain._sig = None
        chain._sample_rate = 44100
        self.assertFalse(chain.available)
        self.assertIsNone(chain.process(np.zeros((8, 2), dtype=np.float32)))
        self.assertFalse(chain.sync(object()))


if __name__ == "__main__":
    unittest.main()
