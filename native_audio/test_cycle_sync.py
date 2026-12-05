"""H11e: sincronizacion por cambio en NativeCycleDriver: el shim pide la misma
config cada ciclo y el envoltorio solo cruza a C++ cuando el valor cambio."""
import os
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from native_cycle import NativeCycleDriver


class FakeLib:
    """Biblioteca falsa que graba las llamadas; devuelve handles validos."""

    def __init__(self):
        self.calls = []
        self._nsrc = 0
        self._ndest = 0

    def srb_cyc_create(self, block, rate):
        return 1

    def srb_cyc_destroy(self, h):
        self.calls.append(("destroy",))

    def srb_cyc_add_source(self, h, sid, flags):
        self.calls.append(("add_source", sid, flags))
        self._nsrc += 1
        return self._nsrc - 1

    def srb_cyc_set_source_flags(self, h, slot, flags):
        self.calls.append(("flags", slot, flags))

    def srb_cyc_add_dest(self, h, name, kind, vol, mute, preview, variant, minus2, rnull, emode):
        self.calls.append(("add_dest", name))
        self._ndest += 1
        return self._ndest - 1

    def srb_cyc_receiver_config(self, h, i, *args):
        self.calls.append(("rcfg", i) + tuple(args))

    def srb_cyc_receiver_stopping(self, h, i, stopping):
        self.calls.append(("stop", i, stopping))

    def srb_cyc_server_config(self, h, on, arr, n, mask):
        self.calls.append(("srv", on, n, mask))


def _receiver(**kw):
    base = dict(enabled=True, muted=False, automatic_active=True, volume=1.0,
                silence_enabled=True, silence_db=-50.0, silence_seconds=4.0,
                fade_in=0.5, fade_out=1.0)
    base.update(kw)
    return SimpleNamespace(**base)


class ChangeOnlySyncTest(unittest.TestCase):
    def setUp(self):
        self.lib = FakeLib()
        self.drv = NativeCycleDriver(self.lib, 480, 48000)

    def tearDown(self):
        self.drv.close()

    def _count(self, kind):
        return sum(1 for c in self.lib.calls if c[0] == kind)

    def test_flags_solo_en_cambio(self):
        self.drv.add_source("deck_1_Principal", 2)
        self.drv.set_source_flags("deck_1_Principal", 2)   # igual que en el alta
        self.drv.set_source_flags("deck_1_Principal", 2)
        self.assertEqual(self._count("flags"), 0)
        self.drv.set_source_flags("deck_1_Principal", 6)   # cambio
        self.drv.set_source_flags("deck_1_Principal", 6)
        self.assertEqual(self._count("flags"), 1)
        self.drv.set_source_flags("deck_1_Principal", 2)   # otro cambio
        self.assertEqual(self._count("flags"), 2)

    def test_receptor_config_solo_en_cambio(self):
        rcv = _receiver()
        for _ in range(5):
            self.drv.receiver_config(0, rcv, ())
        self.assertEqual(self._count("rcfg"), 1)
        self.drv.receiver_config(0, _receiver(volume=0.5), ())
        self.assertEqual(self._count("rcfg"), 2)
        self.drv.receiver_config(0, _receiver(volume=0.5), ())
        self.assertEqual(self._count("rcfg"), 2)
        # Otro receptor tiene su propia cache.
        self.drv.receiver_config(1, rcv, ())
        self.assertEqual(self._count("rcfg"), 3)

    def test_stopping_solo_en_cambio(self):
        for _ in range(3):
            self.drv.receiver_stopping(2, False)
        self.assertEqual(self._count("stop"), 1)
        self.drv.receiver_stopping(2, True)
        self.drv.receiver_stopping(2, True)
        self.assertEqual(self._count("stop"), 2)

    def test_server_config_solo_en_cambio(self):
        for _ in range(3):
            self.drv.server_config(True, ["deck_1_Principal"], [0, 2])
        self.assertEqual(self._count("srv"), 1)
        self.assertTrue(self.drv._server_on)
        self.drv.server_config(True, ["deck_1_Principal"], [0, 3])  # cambia la mascara
        self.assertEqual(self._count("srv"), 2)
        self.drv.server_config(False, [], [])
        self.assertEqual(self._count("srv"), 3)
        self.assertFalse(self.drv._server_on)  # aunque se salte, el flag se actualiza


if __name__ == "__main__":
    unittest.main()
