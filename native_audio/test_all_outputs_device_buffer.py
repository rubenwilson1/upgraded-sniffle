"""Every named physical output follows the configured local playback buffer."""
import ast
import logging
from pathlib import Path
import queue
import time
from types import SimpleNamespace
import unittest
import numpy as np
from native_mixer import NativePlaybackQueue, _lib


class AllOutputsDeviceBufferTest(unittest.TestCase):
    def test_python_queue_all_outputs_use_device_buffer(self):
        self.check_path(False)

    @unittest.skipIf(_lib is None, "native audio library unavailable")
    def test_native_queue_all_outputs_use_device_buffer(self):
        self.check_path(True)

    def output_state(self, use_native, name, start_ms, end_ms=None):
        path = Path(__file__).resolve().parents[1] / 'main_app.py'
        tree = ast.parse(path.read_text(encoding='utf-8'))
        cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'BroadcastMasterBus')
        method = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == '_output')
        class NoNative:
            def __init__(self, *args):
                raise RuntimeError('synthetic fallback')
        streams = []
        def open_stream(**kwargs):
            stream = SimpleNamespace(start=lambda: None, close=lambda: None)
            streams.append((kwargs, stream))
            return stream
        sd = SimpleNamespace(query_devices=lambda *args: {'hostapi': 0},
            query_hostapis=lambda _: {'name': 'fixture'}, OutputStream=open_stream)
        config = SimpleNamespace(output_device=lambda output: 0, audio_buffer_ms=start_ms)
        env = dict(queue=queue, np=np, NativePlaybackQueue=NativePlaybackQueue if use_native else NoNative,
                   time=time, sd=sd, logging=logging, sys=SimpleNamespace(platform='linux'),
                   audio_config=config)
        exec(compile(ast.Module(body=[method], type_ignores=[]), str(path), 'exec'), env)
        bus = SimpleNamespace(_outputs={}, _output_pipes={}, _output_retry={},
            _output_buffer_settings={}, _output_stats={}, sample_rate=44100, block_size=1024,
            _ndevice=False)
        block = np.full((1024, 2), .37, dtype=np.float32)
        env['_output'](bus, name, block)
        if end_ms is not None:
            config.audio_buffer_ms = end_ms
            env['_output'](bus, name, block)
        options = streams[-1][0]
        first_signal = None
        for index in range(6):
            data = np.empty_like(block)
            options['callback'](data, len(data), None, SimpleNamespace(output_underflow=False))
            if np.any(data):
                first_signal = index
                break
        return first_signal, len(streams), options['latency']

    def check_path(self, use_native):
        # At 44.1 kHz/1024 frames, 25 ms primes 2 blocks and 50 ms primes 3.
        for ms, first in ((25, 2), (50, 3)):
            for name in ('monitor', 'monitor2', 'principal', 'master2'):
                with self.subTest(native=use_native, ms=ms, output=name):
                    got, streams, latency = self.output_state(use_native, name, ms)
                    self.assertEqual((got, streams, latency), (first, 1, 'low'))

        # A 25 -> 50 ms change reopens every named physical output.
        for name in ('monitor', 'monitor2', 'principal', 'master2'):
            with self.subTest(native=use_native, change='25->50', output=name):
                got, streams, latency = self.output_state(use_native, name, 25, 50)
                self.assertEqual((got, streams, latency), (3, 2, 'low'))
