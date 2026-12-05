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
import time
import unittest
from unittest import mock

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


# Host con parámetros: declara "SRBVST 2" por stderr, dos parámetros (el 0 es la
# ganancia aplicada al audio) y dos presets.
FAKE_PARAMS_HOST = r"""
import struct, sys
HEADER = struct.Struct("<4sII")
params = {0: ["Ganancia", 0.5, "%"], 1: ["Tono", 0.25, "%"]}
programs = ["Limpio", "Fuerte"]
current = 0
print("SRBVST 2", file=sys.stderr, flush=True)
def read_exact(n):
    buf = b""
    while len(buf) < n:
        chunk = sys.stdin.buffer.read(n - len(buf))
        if not chunk:
            return None
        buf += chunk
    return buf
def entry(index):
    name, value, label = params[index]
    display = str(int(round(value * 100)))
    out = struct.pack("<If", index, value)
    for text in (name, display, label):
        data = text.encode("utf-8")
        out += struct.pack("<H", len(data)) + data
    return out
def reply(body, status=0):
    sys.stdout.buffer.write(HEADER.pack(b"VPR1", len(body), status) + body)
    sys.stdout.buffer.flush()
while True:
    head = read_exact(HEADER.size)
    if head is None:
        break
    magic, a, b = HEADER.unpack(head)
    if magic == b"VST1":
        data = read_exact(a * b * 4)
        if data is None:
            break
        count = a * b
        gain = params[0][1]
        samples = struct.unpack("<%df" % count, data)
        out = struct.pack("<%df" % count, *[s * gain for s in samples])
        sys.stdout.buffer.write(HEADER.pack(b"VST1", a, b) + out)
        sys.stdout.buffer.flush()
    elif magic == b"VPR1":
        cmd, index = a, b
        if cmd == 0:
            body = struct.pack("<I", len(params)) + b"".join(entry(i) for i in sorted(params))
            reply(body)
        elif cmd == 1:
            if index in params:
                reply(entry(index))
            else:
                reply(b"", 1)
        elif cmd == 2:
            raw = read_exact(4)
            if raw is None:
                break
            (value,) = struct.unpack("<f", raw)
            if index in params:
                params[index][1] = value
                reply(entry(index))
            else:
                reply(b"", 1)
        elif cmd == 3:
            body = struct.pack("<Ii", len(programs), current)
            for name in programs:
                data = name.encode("utf-8")
                body += struct.pack("<H", len(data)) + data
            reply(body)
        elif cmd == 4:
            if 0 <= index < len(programs):
                current = index
                name = programs[current].encode("utf-8")
                reply(struct.pack("<iH", current, len(name)) + name)
            else:
                reply(b"", 1)
        else:
            reply(b"", 1)
    else:
        break
"""


class VSTBridgeParamTests(unittest.TestCase):
    def setUp(self):
        self._scripts = []

    def tearDown(self):
        for path in self._scripts:
            try:
                os.unlink(path)
            except OSError:
                pass

    def _bridge(self, script):
        path = _write_script(script)
        self._scripts.append(path)
        bridge = VSTBridge(sys.executable, path, timeout=1.0)
        bridge.start()
        return bridge

    def _close(self, bridge):
        bridge.close()
        if bridge.process is not None:
            try:
                bridge.process.wait(timeout=5)
            except Exception:
                pass

    def _wait_params(self, bridge):
        deadline = time.monotonic() + 5
        while not bridge.params_supported and time.monotonic() < deadline:
            time.sleep(0.05)
        return bridge.params_supported

    def test_soporte_detectado_por_stderr(self):
        """La línea SRBVST 2 del host activa el protocolo de parámetros."""
        bridge = self._bridge(FAKE_PARAMS_HOST)
        try:
            self.assertTrue(self._wait_params(bridge))
        finally:
            self._close(bridge)

    def test_sin_anuncio_no_hay_parametros(self):
        """Sin la línea SRBVST, las llamadas de parámetros devuelven None al momento."""
        bridge = self._bridge(FAKE_HOST)
        try:
            self.assertFalse(bridge.params_supported)
            self.assertIsNone(bridge.list_parameters())
            self.assertIsNone(bridge.get_parameter(0))
        finally:
            self._close(bridge)

    def test_listar_parametros(self):
        bridge = self._bridge(FAKE_PARAMS_HOST)
        try:
            self.assertTrue(self._wait_params(bridge))
            entries = bridge.list_parameters()
            self.assertEqual(len(entries), 2)
            self.assertEqual(entries[0]["index"], 0)
            self.assertEqual(entries[0]["name"], "Ganancia")
            self.assertAlmostEqual(entries[0]["value"], 0.5, places=5)
            self.assertEqual(entries[0]["label"], "%")
            self.assertEqual(entries[1]["name"], "Tono")
        finally:
            self._close(bridge)

    def test_fijar_parametro_cambia_el_audio(self):
        """set_parameter devuelve el estado nuevo y el host lo aplica al audio."""
        bridge = self._bridge(FAKE_PARAMS_HOST)
        try:
            self.assertTrue(self._wait_params(bridge))
            entry = bridge.set_parameter(0, 1.0)
            self.assertIsNotNone(entry)
            self.assertAlmostEqual(entry["value"], 1.0, places=5)
            got = bridge.get_parameter(0)
            self.assertAlmostEqual(got["value"], 1.0, places=5)
            block = np.full((128, 2), 0.2, dtype=np.float32)
            np.testing.assert_allclose(bridge.process_block(block), block, atol=1e-6)
        finally:
            self._close(bridge)

    def test_parametro_desconocido_da_none(self):
        bridge = self._bridge(FAKE_PARAMS_HOST)
        try:
            self.assertTrue(self._wait_params(bridge))
            self.assertIsNone(bridge.get_parameter(99))
            self.assertIsNone(bridge.set_parameter(99, 0.5))
        finally:
            self._close(bridge)

    def test_programas(self):
        bridge = self._bridge(FAKE_PARAMS_HOST)
        try:
            self.assertTrue(self._wait_params(bridge))
            programs = bridge.list_programs()
            self.assertEqual(programs["count"], 2)
            self.assertEqual(programs["current"], 0)
            self.assertEqual(programs["names"], ["Limpio", "Fuerte"])
            changed = bridge.set_program(1)
            self.assertEqual(changed, {"index": 1, "name": "Fuerte"})
            self.assertEqual(bridge.list_programs()["current"], 1)
            self.assertIsNone(bridge.set_program(9))
        finally:
            self._close(bridge)


class _ParamFakeBridge:
    """Puente de mentira con soporte de parámetros para apply_parameters."""

    def __init__(self, plugin, supported=True):
        self.plugin = plugin
        self.params_supported = supported
        self.failed = False
        self.programs = []
        self.values = {}

    def process_block(self, audio):
        return audio

    def set_program(self, index):
        self.programs.append(index)

    def set_parameter(self, index, value):
        self.values[index] = value


class VSTChainApplyParametersTests(unittest.TestCase):
    def test_aplica_preset_y_valores(self):
        bridge = _ParamFakeBridge("c:/plugins/eco.dll")
        chain = VSTChain()
        chain._bridges = (bridge,)
        chain.apply_parameters({"c:/plugins/eco.dll": {"0": 0.7, "3": 0.1}},
                               programs={"c:/plugins/eco.dll": 2})
        self.assertEqual(bridge.programs, [2])
        self.assertEqual(bridge.values, {0: 0.7, 3: 0.1})

    def test_sin_soporte_se_omite(self):
        bridge = _ParamFakeBridge("c:/plugins/eco.dll", supported=False)
        chain = VSTChain()
        chain._bridges = (bridge,)
        chain.apply_parameters({"c:/plugins/eco.dll": {"0": 0.7}},
                               programs={"c:/plugins/eco.dll": 2})
        self.assertEqual(bridge.programs, [])
        self.assertEqual(bridge.values, {})


class VSTChainRestartTests(unittest.TestCase):
    def setUp(self):
        self._scripts = []

    def tearDown(self):
        for path in self._scripts:
            try:
                os.unlink(path)
            except OSError:
                pass

    def _script(self, body):
        path = _write_script(body)
        self._scripts.append(path)
        return path

    def test_reinicio_en_caliente(self):
        """Un puente caído se reemplaza solo por uno nuevo que vuelve a procesar."""
        script = self._script(FAKE_HOST)
        chain = VSTChain()
        bridge = VSTBridge(sys.executable, script)
        bridge.start()
        bridge._spec = (sys.executable, script, 44100)
        chain._bridges = (bridge,)
        chain._rebuild_native()
        block = np.full((128, 2), 0.4, dtype=np.float32)
        np.testing.assert_allclose(chain.process(block), block * 0.5, atol=1e-6)
        bridge.process.kill()
        bridge.process.wait()
        # El bloque siguiente pasa intacto (bypass) y arranca el reinicio.
        np.testing.assert_array_equal(chain.process(block), block)
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            current = chain._bridges[0]
            if current is not bridge and not current.failed:
                break
            time.sleep(0.1)
        else:
            self.fail("el puente caído no fue reemplazado a tiempo")
        try:
            np.testing.assert_allclose(chain.process(block), block * 0.5, atol=1e-6)
        finally:
            chain.close()
            if chain._bridges:
                proc = getattr(chain._bridges[0], "process", None)
                if proc is not None:
                    try:
                        proc.wait(timeout=5)
                    except Exception:
                        pass

    def test_reinicio_imposible_avisa(self):
        """Si el host no arranca en 3 intentos, se llama al failure_callback."""
        chain = VSTChain()
        seen = []
        chain.failure_callback = seen.append
        bridge = _ParamFakeBridge("/nonexistent/no-plugin.py")
        bridge.last_error = "caido"
        bridge.last_detail = ""
        bridge._spec = (sys.executable, "/nonexistent/no-plugin.py", 44100)
        chain._bridges = (bridge,)
        with mock.patch("time.sleep", lambda _s: None):
            chain._restart_async(bridge)
            deadline = time.monotonic() + 10
            while not seen and time.monotonic() < deadline:
                time.sleep(0.05)
        self.assertEqual(len(seen), 1)
        self.assertIn("no-plugin.py", seen[0])
        self.assertIs(chain._bridges[0], bridge)  # sin reemplazo: el caído se queda


if __name__ == "__main__":
    unittest.main()
