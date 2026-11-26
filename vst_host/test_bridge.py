"""Prueba de integración: requiere un plugin VST3 de ganancia estéreo conocido.
Uso: python test_bridge.py VSTBridge64.exe plugin.vst3
"""
import sys
import subprocess
import struct
import math
from array import array

def test(executable, plugin):
    header = struct.Struct("<4sII")
    frames = 1024
    samples = array("f", (0.1 * math.sin(i * 0.02) for i in range(frames * 2)))
    packet = header.pack(b"VST1", frames, 2) + samples.tobytes()
    p = subprocess.Popen([executable, plugin, "44100"], stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    out, err = p.communicate(packet * 8, timeout=30)
    assert p.returncode == 0, (p.returncode, err)
    size = len(packet)
    assert len(out) == size * 8, len(out)
    for offset in range(0, len(out), size):
        assert header.unpack_from(out, offset) == (b"VST1", frames, 2)
        result = array("f")
        result.frombytes(out[offset+header.size:offset+size])
        assert all(math.isfinite(x) for x in result)
    print("Transporte y procesamiento: OK")

if __name__ == "__main__":
    test(*sys.argv[1:])
