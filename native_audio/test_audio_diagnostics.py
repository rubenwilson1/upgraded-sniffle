import ctypes
from pathlib import Path
import tempfile
import unittest

import numpy as np

from audio_diagnostics import AudioDiagnostics, PcmArrivalWatch, native_drain
from native_cycle import NativeCycleDriver
from native_mixer import NativePlaybackQueue, _lib
from remote_audio import RemoteAudioRouter


class AudioDiagnosticsTests(unittest.TestCase):
    def test_arrival_jitter_and_reconnect_are_not_reported_as_packet_loss(self):
        entries = []
        watch = PcmArrivalWatch(lambda *args: entries.append(args), 1,
                                clock=iter([0, 5_000_000, 50_000_000, 250_000_000]).__next__)
        watch.observe()
        watch.observe()
        watch.observe()
        watch.state('desconectada: fixture that must not be recorded')
        watch.state('conectada')
        watch.observe()
        self.assertEqual(entries, [('pcm_gap_at_delivery', 1, 45000, 5000),
                                   ('pcm_disconnected', 1), ('pcm_connected', 1)])

    def test_record_contains_utc_occurrence_and_only_numeric_audio_diagnostics(self):
        with tempfile.TemporaryDirectory() as folder:
            log = AudioDiagnostics(folder)
            log.add('receive_buffer_empty', 1, 20, 1024, epoch_us=1_234_567)
            log.close()
            out = (Path(folder)/'audio-diagnostics.log').read_text(encoding='utf-8')
            self.assertIn('1970-01-01T00:00:01.234567+00:00', out)
            self.assertIn('tipo=receive_buffer_empty canal=1 dato1=20 dato2=1024', out)

    @unittest.skipUnless(_lib is not None, 'native audio library unavailable')
    def test_native_playback_underrun_preserves_output_and_empty_stats(self):
        q = NativePlaybackQueue(4)
        q.put_nowait(np.ones((10, 2), dtype='f'))
        out = np.ones((32, 2), dtype='f')
        self.assertEqual(q.render(out), 10)
        np.testing.assert_array_equal(out[:10], 1)
        np.testing.assert_array_equal(out[10:], 0)
        events, lost = native_drain(q.lib, 'srb_portaudio_output_take_diag', q.handle)
        self.assertEqual(lost, 0)
        self.assertEqual([(x.kind,x.first,x.second) for x in events], [(1,10,32)])
        self.assertGreater(events[0].epoch_us, 1_000_000)
        self.assertEqual(native_drain(q.lib, 'srb_portaudio_output_take_diag', q.handle), ([], 0))
        fn = q.lib.srb_portaudio_output_callback
        fn.argtypes = (ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p)
        fn(None, out.ctypes.data, len(out), None, 4, q.handle)
        events, lost = native_drain(q.lib, 'srb_portaudio_output_take_diag', q.handle)
        self.assertEqual([x.kind for x in events], [2,1])

    @unittest.skipUnless(_lib is not None, 'native audio library unavailable')
    def test_native_receive_queue_primes_then_records_actual_underrun(self):
        drv = NativeCycleDriver.open(1024, 44100)
        self.assertIsNotNone(drv)
        self.addCleanup(drv.close)
        receiver = RemoteAudioRouter().receivers[0]
        receiver.enabled = True
        drv.receiver_config(0, receiver, [])
        self.assertEqual(receiver.buffer_ms, 200)
        drv.run()
        self.assertEqual(native_drain(drv._l, 'srb_cyc_take_rx_diag', drv._h), ([], 0))
        drv.receiver_receive(0, np.ones((9500, 2), dtype='f'))
        for _ in range(10):
            drv.run()
        events, lost = native_drain(drv._l, 'srb_cyc_take_rx_diag', drv._h)
        self.assertEqual(lost, 0)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].kind, 1)
        self.assertLess(events[0].first, events[0].second)
