"""JSON en C++ (json.cpp) con respaldo en el json de Python.

loads/dumps con la misma cara que json: texto UTF-8 estricto, objetos con
orden de inserción, reales con la representación corta de Python. Si el
motor nativo no está o rechaza algo que json aceptaría, se usa json."""
import ctypes
import json as _pyjson
import math
import struct

from native_mixer import _lib


def _prepare():
    if _lib is None:
        return False
    try:
        _lib.srb_json_parse.argtypes = [
            ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p, ctypes.c_size_t]
        _lib.srb_json_parse.restype = ctypes.c_void_p
        _lib.srb_json_free.argtypes = [ctypes.c_void_p]
        _lib.srb_json_free.restype = None
        _lib.srb_json_dump_tokens.argtypes = [
            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int64]
        _lib.srb_json_dump_tokens.restype = ctypes.c_int64
        _lib.srb_json_serialize_tokens.argtypes = [
            ctypes.c_void_p, ctypes.c_size_t, ctypes.c_char_p, ctypes.c_int64,
            ctypes.c_int32]
        _lib.srb_json_serialize_tokens.restype = ctypes.c_int64
        return True
    except AttributeError:
        return False


HAS_NATIVE = _prepare()

I32 = struct.Struct("<i")
I64 = struct.Struct("<q")


class _Tokens:
    def __init__(self, data):
        self.data = data
        self.pos = 0

    def take32(self):
        v = I32.unpack_from(self.data, self.pos)[0]
        self.pos += 4
        return v

    def take64(self):
        v = I64.unpack_from(self.data, self.pos)[0]
        self.pos += 8
        return v

    def read(self):
        tag = self.take32()
        if tag == 0:
            return None
        if tag == 1:
            return bool(self.take32())
        if tag == 2:
            return self.take64()
        if tag == 3:
            return struct.unpack("<d", I64.pack(self.take64()))[0]
        if tag == 4:
            n = self.take32()
            s = self.data[self.pos:self.pos + n]
            self.pos += n
            return bytes(s).decode("utf-8")
        if tag == 5:
            out = []
            while True:
                if I32.unpack_from(self.data, self.pos)[0] == 6:
                    self.pos += 4
                    return out
                out.append(self.read())
        if tag == 7:
            out = {}
            while True:
                t = self.take32()
                if t == 9:
                    return out
                n = self.take32()
                key = bytes(self.data[self.pos:self.pos + n]).decode("utf-8")
                self.pos += n
                out[key] = self.read()
        raise ValueError(f"token desconocido: {tag}")


def _flatten(obj, out, seen):
    oid = id(obj)
    if isinstance(obj, (dict, list, tuple)):
        if oid in seen:
            raise ValueError("estructura circular")
        seen.add(oid)
    if obj is None:
        out += I32.pack(0)
    elif isinstance(obj, bool):
        out += I32.pack(1) + I32.pack(1 if obj else 0)
    elif isinstance(obj, int):
        if not -(1 << 63) <= obj < (1 << 63):
            raise OverflowError("entero fuera de int64")
        out += I32.pack(2) + I64.pack(obj)
    elif isinstance(obj, float):
        if not math.isfinite(obj):
            raise ValueError("float no finito")
        out += I32.pack(3) + struct.pack("<d", obj)
    elif isinstance(obj, str):
        raw = obj.encode("utf-8")
        out += I32.pack(4) + I32.pack(len(raw)) + raw
    elif isinstance(obj, (list, tuple)):
        out += I32.pack(5)
        for item in obj:
            _flatten(item, out, seen)
        out += I32.pack(6)
        seen.discard(oid)
    elif isinstance(obj, dict):
        out += I32.pack(7)
        for key, val in obj.items():
            if not isinstance(key, str):
                raise TypeError("clave no textual")
            raw = key.encode("utf-8")
            out += I32.pack(8) + I32.pack(len(raw)) + raw
            _flatten(val, out, seen)
        out += I32.pack(9)
        seen.discard(oid)
    else:
        raise TypeError(f"tipo no JSON: {type(obj).__name__}")
    return out


def loads(text):
    """Como json.loads sobre str o bytes UTF-8."""
    if isinstance(text, (bytes, bytearray)):
        raw = bytes(text)
    else:
        raw = text.encode("utf-8")
    if not HAS_NATIVE:
        return _pyjson.loads(raw)
    err = ctypes.create_string_buffer(256)
    doc = _lib.srb_json_parse(raw, len(raw), err, len(err))
    if not doc:
        raise ValueError(err.value.decode("utf-8", "replace") or "JSON inválido")
    try:
        cap = _lib.srb_json_dump_tokens(doc, None, 0)
        cap = -cap - 1 if cap < 0 else cap
        buf = ctypes.create_string_buffer(cap)
        n = _lib.srb_json_dump_tokens(doc, buf, cap)
        if n < 0:
            return _pyjson.loads(raw)
        return _Tokens(buf.raw[:n]).read()
    finally:
        _lib.srb_json_free(doc)


def dumps(obj, indent=None):
    """Como json.dumps(obj, ensure_ascii=False): compacto sin indent, o con
    sangría de `indent` espacios y los mismos saltos que json."""
    indent = 0 if indent is None else int(indent)
    if not HAS_NATIVE:
        return _pyjson.dumps(obj, ensure_ascii=False, indent=indent or None,
                             separators=None if indent else (",", ":"))
    try:
        tokens = _flatten(obj, bytearray(), set())
    except (TypeError, ValueError, OverflowError):
        return _pyjson.dumps(obj, ensure_ascii=False, indent=indent or None,
                             separators=None if indent else (",", ":"))
    raw = bytes(tokens)
    cap = _lib.srb_json_serialize_tokens(raw, len(raw), None, 0, indent)
    cap = -cap - 1 if cap < 0 else cap
    buf = ctypes.create_string_buffer(cap)
    n = _lib.srb_json_serialize_tokens(raw, len(raw), buf, cap, indent)
    if n < 0:
        return _pyjson.dumps(obj, ensure_ascii=False, indent=indent or None,
                             separators=None if indent else (",", ":"))
    return buf.raw[:n].decode("utf-8")
