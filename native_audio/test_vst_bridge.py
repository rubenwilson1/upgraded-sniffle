"""Pruebas del puente VST (vst_bridge.py / vst_chain.py) con procesos host
falsos que hablan el protocolo VST1 por tuberías. No necesitan Windows ni
plugins reales: ejercitan el intercambio de audio, el bypass cuando el host
muere o no responde, y la cadena (ganancias, orden y respaldo). En Windows el
mismo código usa el intercambio nativo; aquí se valida el camino Python, que
es el respaldo en todas partes."""
import os
import subprocess
import sys
import tempfile
import unittest

import numpy as np

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, ROOT)

from vst_bridge import VSTBridge
from vst_chain import VSTChain

# Host falso: eco con ganancia 0.5. Responde VPR1 con estado 1 (sin parámetros).
FAKE_HOST = r"""
import struct, sys
HEADER = struct.Struct("<4sII")
def read_exact(n):
    buf = b""
    while len(buf) < n:
        chunk = sys.stdin.buffer.read(n - len(buf))
        if not chunk:
            return None
        buf += chunk
    return buf
while True:
    head = read_exact(HEADER.size)
    if head is None:
        break
    magic, frames, channels = HEADER.unpack(head)
    if magic == b"VST1":
        data = read_exact(frames * channels * 4)
        if data is None:
            break
        count = frames * channels
        samples = struct.unpack("<%df" % count, data)
        out = struct.pack("<%df" % count, *[s * 0.5 for s in samples])
        sys.stdout.buffer.write(HEADER.pack(b"VST1", frames, channels) + out)
        sys.stdout.buffer.flush()
    elif magic == b"VPR1":
        sys.stdout.buffer.write(HEADER.pack(b"VPR1", 0, 1))
        sys.stdout.buffer.flush()
    else:
        break
"""

# Host roto: responde con una magia desconocida.
FAKE_BADMAGIC = r"""
import struct, sys
HEADER = struct.Struct("<4sII")
while True:
    head = sys.stdin.buffer.read(HEADER.size)
    if len(head) < HEADER.size:
        break
    magic, frames, channels = HEADER.unpack(head)
    data = sys.stdin.buffer.read(frames * channels * 4)
    if len(data) < frames * channels * 4:
        break
    sys.stdout.buffer.write(HEADER.pack(b"XXXX", frames, channels) + data)
    sys.stdout.buffer.flush()
"""

# Host mudo: lee pero nunca responde.
FAKE_SILENT = r"""
import sys
while True:
    data = sys.stdin.buffer.read(4096)
    if not data:
        break
"""


def _write_script(body):
    fd, path = tempfile.mkstemp(suffix=".py")
    with os.fdopen(fd, "w") as fh:
        fh.write(body)
    return path


class VSTBridgePipeTests(unittest.TestCase):
    def setUp(self):
        self._scripts = []

    def tearDown(self):
        for path in self._scripts:
            try:
                os.unlink(path)
            except OSError:
                pass

    def _close(self, bridge):
        bridge.close()
        if bridge.process is not None:
            try:
                bridge.process.wait(timeout=5)
            except Exception:
                pass

    def _bridge(self, script, timeout=0.5):
        path = _write_script(script)
        self._scripts.append(path)
        bridge = VSTBridge(sys.executable, path, timeout=timeout)
        bridge.start()
        return bridge

    def test_intercambio_audio(self):
        """El host falso devuelve el bloque escalado; varios bloques seguidos."""
        bridge = self._bridge(FAKE_HOST)
        try:
            for _ in range(3):
                block = np.linspace(-0.4, 0.4, 256 * 2, dtype=np.float32).reshape(256, 2)
                out = bridge.process_block(block)
                self.assertFalse(bridge.failed)
                self.assertEqual(out.shape, block.shape)
                self.assertEqual(out.dtype, np.float32)
                np.testing.assert_allclose(out, block * 0.5, atol=1e-6)
        finally:
            self._close(bridge)

    def test_respuesta_invalida_es_bypass(self):
        """Magia desconocida: el bloque pasa intacto y el puente queda marcado."""
        bridge = self._bridge(FAKE_BADMAGIC)
        try:
            block = np.full((128, 2), 0.3, dtype=np.float32)
            out = bridge.process_block(block)
            np.testing.assert_array_equal(out, block)
            self.assertTrue(bridge.failed)
        finally:
            self._close(bridge)

    def test_host_mudo_es_bypass_por_timeout(self):
        """Sin respuesta: bypass tras el timeout, sin marcar el puente al primer fallo."""
        bridge = self._bridge(FAKE_SILENT, timeout=0.05)
        try:
            block = np.full((128, 2), 0.3, dtype=np.float32)
            out = bridge.process_block(block)
            np.testing.assert_array_equal(out, block)
            self.assertFalse(bridge.failed)  # un timeout suelto no tumba el puente
            self.assertEqual(bridge.missed, 1)
        finally:
            self._close(bridge)

    def test_host_muerto_es_bypass(self):
        """El proceso termina: el bloque pasa intacto y el puente se marca."""
        bridge = self._bridge(FAKE_HOST)
        bridge.process.kill()
        bridge.process.wait()
        block = np.full((128, 2), 0.3, dtype=np.float32)
        out = bridge.process_block(block)
        np.testing.assert_array_equal(out, block)
        self.assertTrue(bridge.failed)
        self._close(bridge)


class _FakeBridge:
    """Puente de mentira para la cadena: escala por una ganancia fija."""

    def __init__(self, gain, failed=False):
        self.gain = gain
        self.failed = failed

    def process_block(self, audio):
        if self.failed:
            return audio
        return audio * self.gain


class VSTChainTests(unittest.TestCase):
    def _chain(self, bridges, input_db=0.0, output_db=0.0):
        chain = VSTChain()
        chain._bridges = tuple(bridges)
        chain.input_db = input_db
        chain.output_db = output_db
        return chain

    def test_ganancias_y_orden(self):
        """Dos puentes en cascada multiplican sus ganancias en orden."""
        chain = self._chain([_FakeBridge(0.5), _FakeBridge(0.25)])
        block = np.linspace(-0.1, 0.1, 128 * 2, dtype=np.float32).reshape(128, 2)
        out = chain.process(block)
        np.testing.assert_allclose(out, block * 0.125, atol=1e-6)

    def test_ganancia_entrada_salida(self):
        """La ganancia de entrada/salida de la cadena envuelve a los puentes."""
        chain = self._chain([_FakeBridge(1.0)], input_db=6.0, output_db=-6.0)
        block = np.full((128, 2), 0.05, dtype=np.float32)
        out = chain.process(block)
        np.testing.assert_allclose(out, block, atol=1e-3)

    def test_puente_muerto_se_salta(self):
        """Un puente marcado no procesa; si todos mueren, sale el audio original."""
        chain = self._chain([_FakeBridge(0.5, failed=True), _FakeBridge(0.25)])
        block = np.full((128, 2), 0.1, dtype=np.float32)
        np.testing.assert_allclose(chain.process(block), block * 0.25, atol=1e-6)
        dead = self._chain([_FakeBridge(0.5, failed=True)])
        np.testing.assert_array_equal(dead.process(block), block)

    def test_sin_puentes_pasa_intacto(self):
        chain = self._chain([])
        block = np.full((128, 2), 0.1, dtype=np.float32)
        np.testing.assert_array_equal(chain.process(block), block)
        self.assertFalse(chain.has_active())

    def test_has_active(self):
        self.assertTrue(self._chain([_FakeBridge(1.0)]).has_active())
        self.assertFalse(self._chain([_FakeBridge(1.0, failed=True)]).has_active())


if __name__ == "__main__":
    unittest.main()
