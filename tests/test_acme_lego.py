import ast
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from acme_lego import lego_command, lego_major


class LegoTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / 'profile ACME'
        self.root.mkdir()
        self.host = 'stream.example.test'
        self.mail = 'radio@example.test'
        self.exe = str(self.root / 'lego client.exe')
        self.cert = self.root / 'certificates' / (self.host + '.crt')
        self.flags = ['--path', str(self.root), '--email', self.mail, '--domains', self.host,
                      '--accept-tos', '--http']

    def command(self, major, **kwargs):
        answer = subprocess.CompletedProcess([], 0, f'lego version {major}.8.0 windows/amd64\r\n'.encode())
        with patch('acme_lego.subprocess.run', return_value=answer) as process:
            args = lego_command(self.exe, self.root, self.mail, self.host, **kwargs)
            self.assertEqual(process.call_args.args[0], [self.exe, '--version'])
            return args

    def test_v4_v5_issue_and_renew(self):
        self.assertEqual(self.command(4), [self.exe, *self.flags, 'run'])
        self.assertEqual(self.command(5), [self.exe, 'run', *self.flags])
        self.cert.parent.mkdir()
        self.cert.touch()
        self.assertEqual(self.command(4), [self.exe, *self.flags, 'renew', '--days', '30'])
        self.assertEqual(self.command(5), [self.exe, 'run', *self.flags, '--renew-days', '30'])
        self.assertEqual(self.command(5, renew_days=2, profile='shortlived'),
                         [self.exe, 'run', *self.flags, '--profile', 'shortlived', '--renew-days', '2'])

    def test_never_migrates_store(self):
        self.cert.parent.mkdir()
        account = self.root / 'accounts' / 'test-ca' / self.mail / 'account.json'
        account.parent.mkdir(parents=True)
        (account.parent / 'keys').mkdir()
        account.write_text('{"registration": {}}', encoding='utf-8')
        marker = self.cert.with_suffix('.json')
        for major, data in ((5, {'domain': self.host}), (4, {'origin': 'command'})):
            marker.write_text(json.dumps(data), encoding='utf-8')
            original = marker.read_bytes()
            with self.subTest(major=major), self.assertRaisesRegex(RuntimeError, 'otra versión'):
                self.command(major)
            self.assertEqual(marker.read_bytes(), original)
        marker.unlink()
        with self.assertRaisesRegex(RuntimeError, 'otra versión'):
            self.command(5)
        self.assertTrue((account.parent / 'keys').is_dir())

    def test_unknown_or_missing_executable_fails_closed(self):
        for outs in (b'', b'lego version 6.0.0', b'unrelated tool 5.8.0'):
            with self.subTest(outs=outs), patch('acme_lego.subprocess.run', return_value=subprocess.CompletedProcess([], 0, outs)):
                with self.assertRaisesRegex(RuntimeError, 'no compatible'):
                    lego_major(self.exe)
        with patch('acme_lego.subprocess.run', side_effect=FileNotFoundError):
            with self.assertRaisesRegex(RuntimeError, 'comprobar la versión'):
                lego_major(self.exe)

    def test_all_existing_call_paths_share_command(self):
        base = Path(__file__).resolve().parents[1]
        for name, funcs in (('server.py', ('worker', 'request_le')),
                            ('remote_bridge_http_acme.py', ('renew',))):
            tree = ast.parse((base / name).read_text(encoding='utf-8'))
            for name in funcs:
                defs = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == name]
                self.assertTrue(any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                                    and n.func.id == 'lego_command' for fn in defs for n in ast.walk(fn)), name)


if __name__ == '__main__':
    unittest.main()
