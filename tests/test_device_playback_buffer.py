import ast
from pathlib import Path
import unittest
from types import SimpleNamespace

from audio_buffer import LOCAL_PLAYBACK_BUFFER_OPTIONS_MS, normalize_local_playback_buffer_ms


class DevicePlaybackBufferTests(unittest.TestCase):
    def test_direct_playback_passes_every_ui_value_to_both_stream_implementations(self):
        source = Path(__file__).resolve().parents[1] / 'player.py'
        tree = ast.parse(source.read_text(encoding='utf-8'))
        for node in ast.walk(tree):
            body = getattr(node, 'body', None)
            if not isinstance(body, list):
                continue
            first = next((i for i,n in enumerate(body) if isinstance(n, ast.Assign)
                         and isinstance(n.targets[0], ast.Name) and n.targets[0].id == 'buffer_ms'), None)
            if first is not None:
                snippet = body[first:first+4]
                break
        else:
            self.fail('Device stream construction is missing')
        fixture = compile(ast.Module(body=snippet, type_ignores=[]), str(source), 'exec')
        for ms in LOCAL_PLAYBACK_BUFFER_OPTIONS_MS:
            for use_native in (False, True):
                with self.subTest(ms=ms, native=use_native):
                    values = []
                    def capture(latency):
                        values.append(latency)
                        return object()
                    scope = dict(config=SimpleNamespace(audio_buffer_ms=ms),
                         native_audio_io=SimpleNamespace(HAS_NATIVE=use_native,
                             NativeOutputStream=lambda *args: capture(args[-1])),
                         sd=SimpleNamespace(OutputStream=lambda **kw: capture(kw['latency'])),
                         _shared_audio_settings=lambda *args: None, target_dev=0,
                         device_id=0, samplerate=44100, channels=2,
                         normalize_local_playback_buffer_ms=normalize_local_playback_buffer_ms)
                    exec(fixture, scope)
                    self.assertEqual(values, [ms/1000])

    def test_retired_25_uses_50_not_fallback(self):
        self.assertEqual(normalize_local_playback_buffer_ms(25), 50)

    def test_invalid_direct_values_keep_previous_safe_fallback(self):
        for value in ('broken', None, 21, 123, float('inf')):
            self.assertEqual(normalize_local_playback_buffer_ms(value), 500)
