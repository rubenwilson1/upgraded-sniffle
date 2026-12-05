"""Pruebas de la capa de audio nativa (audio_io.cpp) contra un PortAudio
falso compilado al vuelo: carga dinámica, enumeración, apertura de stream con
los parámetros exactos, escritura de bloques, corte de búfer y cierre."""
import ctypes
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, __file__.rsplit("/", 2)[0])

import native_audio_io  # noqa: E402
from native_mixer import _lib  # noqa: E402


def _build_fake():
    cc = shutil.which("cc") or shutil.which("gcc")
    if cc is None or sys.platform == "win32":
        return None
    src = os.path.join(os.path.dirname(__file__), "fake_portaudio.c")
    out = os.path.join(tempfile.mkdtemp(prefix="fakepa-"), "libfakeportaudio.so")
    result = subprocess.run([cc, "-shared", "-fPIC", "-o", out, src],
                            capture_output=True, text=True)
    if result.returncode != 0:
        return None
    return out


FAKE_PATH = _build_fake()


@unittest.skipIf(FAKE_PATH is None or not native_audio_io.HAS_NATIVE,
                 "sin compilador o sin biblioteca nativa")
class NativeAudioIOTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not native_audio_io.load(FAKE_PATH):
            raise unittest.SkipTest("no carga el PortAudio falso")
        cls.fake = ctypes.CDLL(FAKE_PATH)
        cls.fake.fakepa_reset.restype = None
        cls.fake.fakepa_written_frames.restype = ctypes.c_ulong
        cls.fake.fakepa_last_rate.restype = ctypes.c_double
        cls.fake.fakepa_last_latency.restype = ctypes.c_double
        cls.fake.fakepa_last_blocksize.restype = ctypes.c_ulong

    def setUp(self):
        self.fake.fakepa_reset()

    def test_enumeration(self):
        devices = native_audio_io.devices()
        self.assertEqual(len(devices), 2)
        speakers = devices[0]
        self.assertEqual(speakers["name"], "Fake Speakers")
        self.assertEqual(speakers["hostapi"], "FakeAPI")
        self.assertEqual(speakers["max_output_channels"], 2)
        self.assertEqual(speakers["max_input_channels"], 0)
        self.assertEqual(speakers["default_samplerate"], 48000.0)
        mic = devices[1]
        self.assertEqual(mic["max_input_channels"], 2)
        self.assertEqual(mic["max_output_channels"], 0)
        self.assertEqual(native_audio_io.default_output_device(), 0)

    def test_open_passes_exact_stream_parameters(self):
        stream = native_audio_io.NativeOutputStream(0, 48000.0, 2, blocksize=1024, latency=0.5)
        self.assertEqual(self.fake.fakepa_open_count(), 1)
        self.assertEqual(self.fake.fakepa_last_device(), 0)
        self.assertEqual(self.fake.fakepa_last_channels(), 2)
        self.assertEqual(self.fake.fakepa_last_rate(), 48000.0)
        self.assertEqual(self.fake.fakepa_last_blocksize(), 1024)
        self.assertEqual(self.fake.fakepa_last_latency(), 0.5)
        stream.start()
        self.assertEqual(self.fake.fakepa_start_count(), 1)
        block = np.zeros((1024, 2), dtype=np.float32)
        self.assertFalse(stream.write(block))
        self.assertFalse(stream.write(block))
        self.assertEqual(self.fake.fakepa_written_frames(), 2048)
        self.assertTrue(stream.active())
        stream.close()
        self.assertEqual(self.fake.fakepa_close_count(), 1)
        self.assertEqual(self.fake.fakepa_stop_count(), 1)

    def test_underflow_maps_to_true(self):
        stream = native_audio_io.NativeOutputStream(0, 48000.0, 2)
        stream.start()
        self.fake.fakepa_set_write_error(native_audio_io.paOutputUnderflowed)
        block = np.zeros((512, 2), dtype=np.float32)
        self.assertTrue(stream.write(block))
        self.fake.fakepa_set_write_error(0)
        self.assertFalse(stream.write(block))
        stream.abort()
        self.assertEqual(self.fake.fakepa_close_count(), 1)

    def test_mono_writes_left_channel_frames(self):
        stream = native_audio_io.NativeOutputStream(0, 48000.0, 1)
        stream.start()
        block = np.ones((256, 2), dtype=np.float32)
        self.assertFalse(stream.write(block))
        self.assertEqual(self.fake.fakepa_written_frames(), 256)
        stream.abort()

    def test_open_failure_reports_portaudio_text(self):
        self.fake.fakepa_set_open_error(-9999)
        with self.assertRaises(OSError) as ctx:
            native_audio_io.NativeOutputStream(0, 48000.0, 2)
        self.assertIn("Fake error", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
