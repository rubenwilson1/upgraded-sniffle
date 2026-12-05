"""Paridad del JSON nativo (json.cpp) contra el json de Python: casos
dirigidos y fuzz determinista de dumps/loads."""
import json
import math
import random
import struct
import sys
import unittest

sys.path.insert(0, __file__.rsplit("/", 2)[0])

import native_json  # noqa: E402


def compact(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


class JsonTargetedTests(unittest.TestCase):
    def test_scalars(self):
        for v in (None, True, False, 0, -1, 2**62, -(2**62), "", "hola"):
            self.assertEqual(native_json.dumps(v), compact(v))
            self.assertEqual(native_json.loads(compact(v)), v)

    def test_float_repr_matches_python(self):
        vals = [0.1, 0.2, 0.30000000000000004, 1.5, 2.0, -0.0, 1e16, 1e-5,
                1e100, 1e-100, 5e-324, 1.7976931348623157e308,
                1 / 3, 2 / 3, 123456789012345.6, 3.141592653589793,
                1234567890123456789.0]
        for v in vals:
            self.assertEqual(native_json.dumps(v), repr(v), v)

    def test_escapes_and_utf8(self):
        s = "a\"b\\c\nd\te\rf\bg\fh\x01\x1f i/ñ漢😀"
        self.assertEqual(native_json.dumps(s), compact(s))
        self.assertEqual(native_json.loads(compact(s)), s)
        # Escapes  ú producidos por ensure_ascii=True también se leen.
        self.assertEqual(native_json.loads(json.dumps(s)), s)

    def test_surrogate_pairs(self):
        self.assertEqual(native_json.loads('"\\ud83d\\ude00"'), "\U0001F600")
        self.assertEqual(native_json.loads('"\\u00f1"'), "ñ")

    def test_empty_and_nested(self):
        for v in ([], {}, [[[]]], {"a": {"b": {"c": []}}}):
            self.assertEqual(native_json.dumps(v), compact(v))
            self.assertEqual(native_json.loads(compact(v)), v)

    def test_deep_nesting(self):
        v = cur = []
        for _ in range(100):
            nxt = []
            cur.append(nxt)
            cur = nxt
        self.assertEqual(native_json.loads(compact(v)), v)

    def test_int64_edges(self):
        for v in (2**63 - 1, -(2**63) + 1):
            self.assertEqual(native_json.loads(str(v)), v)
            self.assertEqual(native_json.dumps(v), str(v))

    def test_invalid_json_rejected(self):
        for bad in ('[1,]', "{'a':1}", "NaN", "Infinity", "[1 2]",
                    '{"a":1} extra', '"sin cerrar', "", "  "):
            with self.assertRaises(ValueError, msg=bad):
                native_json.loads(bad)

    def test_trailing_content_rejected(self):
        with self.assertRaises(ValueError):
            native_json.loads("{} {}")

    def test_key_order_preserved(self):
        text = '{"z":1,"a":2,"m":3}'
        self.assertEqual(list(native_json.loads(text)), ["z", "a", "m"])
        obj = {"z": 1, "a": 2, "m": 3}
        self.assertEqual(native_json.dumps(obj), text)

    def test_indent_matches_python(self):
        samples = [
            {"a": 1, "b": [1, 2.5, None, True, "x"], "c": {"d": "ñ"},
             "e": [], "f": {}},
            {"nested": [[[{"k": "v", "l": [1, {"m": 2}]}]]]},
            [], {}, {"x": [{"y": []}, {}]}, [1, [2, [3]]],
        ]
        for s in samples:
            for ind in (1, 2, 4, 8):
                ref = json.dumps(s, ensure_ascii=False, indent=ind)
                self.assertEqual(native_json.dumps(s, indent=ind), ref,
                                 (s, ind))
                self.assertEqual(native_json.loads(ref), s)

    def test_fallback_types(self):
        # Lo que el aplanado no admite cae al json de Python.
        self.assertEqual(native_json.dumps({1: "x"}), compact({1: "x"}))
        self.assertEqual(native_json.dumps((1, 2)), "[1,2]")
        big = 2**70
        self.assertEqual(native_json.dumps(big), str(big))


@unittest.skipUnless(native_json.HAS_NATIVE, "motor nativo no disponible")
class JsonFuzzTests(unittest.TestCase):
    def random_float(self, rng):
        choice = rng.randrange(4)
        if choice == 0:
            return rng.uniform(-1e6, 1e6)
        if choice == 1:
            return rng.choice([0.0, -0.0, 1.0, -1.5, 0.1, 1e-5, 1e16])
        if choice == 2:
            while True:
                bits = rng.getrandbits(64)
                v = struct.unpack("<d", struct.pack("<Q", bits))[0]
                if math.isfinite(v):
                    return v
        return float(rng.randrange(-10**12, 10**12))

    def random_value(self, rng, depth):
        kind = rng.randrange(8 if depth < 5 else 5)
        if kind == 0:
            return rng.choice([None, True, False])
        if kind == 1:
            return rng.randrange(-(2**63), 2**63)
        if kind == 2:
            return self.random_float(rng)
        if kind == 3:
            n = rng.randrange(0, 12)
            return "".join(rng.choice("abñé漢😀\"\\\n\t\x01/") for _ in range(n))
        if kind in (4, 5):
            return [self.random_value(rng, depth + 1)
                    for _ in range(rng.randrange(0, 5))]
        return {f"k{i}{rng.choice('xyñ')}": self.random_value(rng, depth + 1)
                for i in range(rng.randrange(0, 5))}

    def test_fuzz_parity(self):
        rng = random.Random(20261205)
        for trial in range(600):
            obj = self.random_value(rng, 0)
            ref = compact(obj)
            got = native_json.dumps(obj)
            self.assertEqual(got, ref, f"trial {trial}: {obj!r}")
            self.assertEqual(native_json.loads(ref), json.loads(ref),
                             f"trial {trial} loads: {ref[:200]}")
            indent = rng.choice([1, 2, 4])
            self.assertEqual(native_json.dumps(obj, indent=indent),
                             json.dumps(obj, ensure_ascii=False, indent=indent),
                             f"trial {trial} indent {indent}: {obj!r}")


if __name__ == "__main__":
    unittest.main()
