"""Inspect the first real callback block without opening an audio device."""
import ast
import logging
from pathlib import Path
import queue
import time
from types import SimpleNamespace
import unittest
import numpy as np
from native_mixer import NativePlaybackQueue, _lib


class MonitorNoPrefillTest(unittest.TestCase):
    def test_first_monitor_signal_is_not_behind_silent_software_reserve(self):
        self.check_path(False)

    @unittest.skipIf(_lib is None, "native audio library unavailable")
    def test_native_playback_queue_has_no_monitor_prefill(self):
        self.check_path(True)

    def check_path(self, use_native):
        path = Path(__file__).resolve().parents[1] / 'main_app.py'
        tree = ast.parse(path.read_text(encoding='utf-8'))
        cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'BroadcastMasterBus')
        method = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == '_output')
        class NoNative:
            def __init__(self, *args):
                raise RuntimeError('synthetic fallback')
        options = []
        def open_stream(**kwargs):
            options.append(kwargs)
            return SimpleNamespace(start=lambda: None)
        sd = SimpleNamespace(query_devices=lambda *args: {'hostapi': 0},
            query_hostapis=lambda _: {'name': 'fixture'}, OutputStream=open_stream)
        env = dict(queue=queue, np=np, NativePlaybackQueue=NativePlaybackQueue if use_native else NoNative, time=time, sd=sd,
                   logging=logging, sys=SimpleNamespace(platform='linux'),
                   audio_config=SimpleNamespace(output_device=lambda name: 0, audio_buffer_ms=100))
        exec(compile(ast.Module(body=[method], type_ignores=[]), str(path), 'exec'), env)
        bus = SimpleNamespace(_outputs={}, _output_pipes={}, _output_retry={},
            _output_buffer_settings={}, _output_stats={}, sample_rate=44100, block_size=1024,
            _ndevice=False)
        block = np.full((1024, 2), .37, dtype=np.float32)
        for name in ('monitor','monitor2','principal','master2'):
            env['_output'](bus, name, block)
            data = np.empty_like(block)
            opts = options[-1]
            opts['callback'](data, len(data), None, SimpleNamespace(output_underflow=False))
            self.assertEqual(opts['latency'], 'low')  # sound device policy unchanged
            if name.startswith('monitor'):
                np.testing.assert_array_equal(data, block)
            else:
                np.testing.assert_array_equal(data, np.zeros_like(block))
