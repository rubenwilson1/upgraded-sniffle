"""Pruebas del orquestador VST nativo (vst_orchestrator.cpp) a través de la
integración real vst_bridge/vst_chain: modo nativo activo, cascada, ganancias,
restauración del audio original cuando toda la cadena cae, picos, timeout, y
el camino Python de respaldo forzando la ausencia de biblioteca."""
import os
import sys
import time
import unittest
from unittest import mock

import numpy as np

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, ROOT)

import native_vst
from vst_bridge import VSTBridge
from vst_chain import VSTChain
from native_audio.test_vst_bridge import (
    FAKE_HOST, FAKE_SILENT, FAKE_PARAMS_HOST, _write_script)


@unittest.skipUnless(native_vst.HAS_NATIVE, "srb_audio sin orquestador VST nativo")
class NativeOrchestratorTests(unittest.TestCase):
    def setUp(self):
        self._scripts = []
        self._bridges = []

    def tearDown(self):
        for bridge in self._bridges:
            try:
                bridge.close()
                if bridge.process is not None:
                    bridge.process.wait(timeout=5)
            except Exception:
                pass
        for path in self._scripts:
            try:
                os.unlink(path)
            except OSError:
                pass

    def _bridge(self, script=FAKE_HOST, timeout=0.5):
        path = _write_script(script)
        self._scripts.append(path)
        bridge = VSTBridge(sys.executable, path, timeout=timeout)
        bridge.start()
        self._bridges.append(bridge)
        return bridge

    def _chain(self, bridges, input_db=0.0, output_db=0.0):
        chain = VSTChain()
        chain._bridges = tuple(bridges)
        chain.input_db = input_db
        chain.output_db = output_db
        chain._rebuild_native()
        return chain

    def test_modo_nativo_activo(self):
        bridge = self._bridge()
        self.assertIsNotNone(bridge._nb)
        block = np.full((128, 2), 0.4, dtype=np.float32)
        np.testing.assert_allclose(bridge.process_block(block), block * 0.5, atol=1e-6)

    def _ready_bridge(self):
        # Popen returns before the mock Python host is ready on a loaded runner.
        # The handshake uses stderr, not an audio retry or a longer chain timeout.
        ready_host = FAKE_HOST.replace("while True:\n    head", "print('FIXTURE_READY', file=sys.stderr, flush=True)\nwhile True:\n    head", 1)
        bridge = self._bridge(ready_host)
        deadline = time.monotonic() + 5
        while "FIXTURE_READY" not in bridge.stderr_tail and bridge.process.poll() is None and time.monotonic() < deadline:
            time.sleep(.005)
        self.assertIn("FIXTURE_READY", bridge.stderr_tail, "el host de prueba no arrancó")
        return bridge

    def test_cascada_y_ganancias_nativas(self):
        chain = self._chain([self._ready_bridge(), self._ready_bridge()])
        block = np.linspace(-0.1, 0.1, 256, dtype=np.float32).reshape(128, 2)
        np.testing.assert_allclose(chain.process(block), block * 0.25, atol=1e-6)
        envolvente = self._chain([self._ready_bridge()], input_db=6.0, output_db=-6.0)
        out = envolvente.process(block)
        np.testing.assert_allclose(out, block * 0.5, atol=1e-3)

    def test_toda_la_cadena_cae_y_sale_el_original(self):
        bridges = [self._ready_bridge(), self._ready_bridge()]
        chain = self._chain(bridges, input_db=12.0)
        block = np.full((128, 2), 0.1, dtype=np.float32)
        ganancia = 10 ** (12.0 / 20) * 0.5 * 0.5  # entrada + dos puentes en cascada
        np.testing.assert_allclose(chain.process(block), block * ganancia, atol=1e-3)
        for bridge in bridges:
            bridge.process.kill()
            bridge.process.wait()
        # Con todos caídos: el original intacto (sin la ganancia de entrada).
        np.testing.assert_allclose(chain.process(block), block, atol=1e-6)
        self.assertFalse(chain.has_active())

    def test_picos_nativos(self):
        chain = self._chain([self._ready_bridge()])
        block = np.full((128, 2), 0.4, dtype=np.float32)
        chain.process(block)
        self.assertAlmostEqual(chain.peak_levels[0], 0.4, places=5)  # entrada
        self.assertAlmostEqual(chain.peak_levels[1], 0.2, places=5)  # salida

    def test_timeout_nativo_no_tumba_al_primer_fallo(self):
        bridge = self._bridge(FAKE_SILENT, timeout=0.05)
        block = np.full((128, 2), 0.3, dtype=np.float32)
        out = bridge.process_block(block)
        np.testing.assert_array_equal(out, block)
        self.assertFalse(bridge.failed)
        self.assertEqual(bridge.missed, 1)

    def test_cien_fallos_seguidos_tumban_el_puente(self):
        """100 timeouts sin respuesta marcan el puente (respuesta sostenida)."""
        bridge = self._bridge(FAKE_SILENT, timeout=0.001)
        block = np.full((64, 2), 0.3, dtype=np.float32)
        for _ in range(105):
            bridge.process_block(block)
        self.assertTrue(bridge.failed)
        self.assertGreaterEqual(bridge.missed, 100)

    def test_respuesta_tardia_se_drena_y_recupera(self):
        """Una respuesta que llega tarde se descarta; el puente se recupera."""
        ready = "print('HOST_AUDIO_READY', file=sys.stderr, flush=True)"
        response = "        sys.stdout.buffer.flush()"
        slow = FAKE_HOST.replace("while True:\n    head", ready + "\nwhile True:\n    head", 1)
        slow = "import time\n" + slow.replace(response, response +
            "\n        print('RESPONSE_WRITTEN', file=sys.stderr, flush=True)", 1).replace(
                "        sys.stdout.buffer.write(HEADER.pack(b\"VST1\", frames, channels) + out)",
                "        time.sleep(.05)\n        sys.stdout.buffer.write(HEADER.pack(b\"VST1\", frames, channels) + out)", 1)
        bridge = self._bridge(slow, timeout=.01)
        def await_marker(marker):
            limit = time.monotonic() + 4
            while marker not in bridge.stderr_tail and bridge.process.poll() is None and time.monotonic() < limit:
                time.sleep(.01)
            self.assertIn(marker, bridge.stderr_tail)
        await_marker('HOST_AUDIO_READY')
        first = np.full((64, 2), .4, dtype=np.float32)
        second = np.full_like(first, .6)
        np.testing.assert_array_equal(bridge.process_block(first), first)
        self.assertEqual(bridge.missed, 1)
        await_marker('RESPONSE_WRITTEN')
        bridge.timeout = .4
        # The pump may not yet have read the actual pipe response. Bypass is
        # valid until then, but a stale first block must never be returned.
        for _attempt in range(25):
            rendered = bridge.process_block(second)
            if not np.array_equal(rendered, second):
                break
            time.sleep(.015)
        np.testing.assert_allclose(rendered, second * .5, atol=1e-6)
        self.assertEqual(bridge.missed, 0)
        self.assertFalse(bridge.failed)

    def test_parametros_nativos(self):
        bridge = self._bridge(FAKE_PARAMS_HOST, timeout=1.0)
        deadline = time.monotonic() + 5
        while not bridge.params_supported and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertTrue(bridge.params_supported)
        entries = bridge.list_parameters()
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0]["name"], "Ganancia")
        entry = bridge.set_parameter(0, 1.0)
        self.assertAlmostEqual(entry["value"], 1.0, places=5)
        block = np.full((128, 2), 0.2, dtype=np.float32)
        np.testing.assert_allclose(bridge.process_block(block), block, atol=1e-6)


class PythonFallbackForcedTests(unittest.TestCase):
    """Sin biblioteca nativa, todo sigue funcionando por el camino Python."""

    def test_intercambio_python_forzado(self):
        with mock.patch.object(native_vst, "HAS_NATIVE", False):
            path = _write_script(FAKE_HOST)
            try:
                bridge = VSTBridge(sys.executable, path, timeout=0.5)
                bridge.start()
                self.assertIsNone(bridge._nb)
                block = np.full((128, 2), 0.4, dtype=np.float32)
                np.testing.assert_allclose(bridge.process_block(block), block * 0.5, atol=1e-6)
                bridge.close()
                bridge.process.wait(timeout=5)
            finally:
                os.unlink(path)


if __name__ == "__main__":
    unittest.main()
