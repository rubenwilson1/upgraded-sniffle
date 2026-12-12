import ast
from pathlib import Path
import queue
from types import SimpleNamespace
import unittest


class IntegratedEncoderBufferTests(unittest.TestCase):
    def test_native_and_fallback_only_expand_integrated_pcm(self):
        source = Path(__file__).resolve().parents[1] / 'stream_encoder.py'
        tree = ast.parse(source.read_text(encoding='utf-8'))
        method = next(n for n in ast.walk(tree)
                      if isinstance(n, ast.FunctionDef) and n.name == '_new_pcm_queue')
        for fallback in (False, True):
            def native(capacity):
                if fallback:
                    raise RuntimeError('no native fixture')
                return SimpleNamespace(maxsize=capacity)
            env = dict(queue=queue, sys=SimpleNamespace(platform='win32'), NativeEncoderQueue=native)
            exec(compile(ast.Module(body=[method], type_ignores=[]), str(source), 'exec'), env)
            for mode, expected in (('Servidor Integrado', 72), ('Icecast', 64), ('Shoutcast', 64)):
                self.assertEqual(env['_new_pcm_queue'](SimpleNamespace(server_type=mode)).maxsize, expected)
