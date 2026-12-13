import ast
import datetime
import errno
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as S
from unittest.mock import patch

import hourly_lookup_diag


class LookupDiagnosticTests(unittest.TestCase):
    def setUp(self):
        src = Path(__file__).resolve().parents[1] / 'main_app.py'
        methods = {'_find_time_announcement', '_time_announcement_names'}
        ns = dict(os=os, PROFILE_NAME='Onda de prueba')
        for n in ast.walk(ast.parse(src.read_text(encoding='utf-8'))):
            if isinstance(n, ast.FunctionDef) and n.name in methods:
                exec(compile(ast.Module(body=[n], type_ignores=[]), str(src), 'exec'), ns)
        self.window = S(_TIME_ANNOUNCEMENT_EXTENSIONS=('.mp3', '.wav'), audio_engine=S(time_announcement_format=24))
        self.window._time_announcement_names = lambda now: ns['_time_announcement_names'](self.window, now)
        self.find = lambda now, *folders, **kw: ns['_find_time_announcement'](self.window, now, *folders, **kw)
        self.now = datetime.datetime(2026, 12, 12, 23)

    def test_success_still_uses_first_folder_and_is_silent(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as other:
            expected = Path(d) / 'h11m00.mp3'
            expected.touch()
            (Path(other) / 'h23m00.mp3').touch()
            with patch.object(hourly_lookup_diag, 'describe_lookup_failure') as report:
                self.assertEqual(self.find(self.now, d, other, diagnostic=True), str(expected))
                report.assert_not_called()

    def test_1300_finds_visible_basename_in_either_clock_format(self):
        with tempfile.TemporaryDirectory() as d:
            expected = Path(d) / 'h13m00.wav'
            expected.touch()
            stamp = self.now.replace(hour=13)
            for fmt, names in ((12, ('h01m00.mp3', 'h13m00.mp3')), (24, ('h13m00.mp3', 'h01m00.mp3'))):
                self.window.audio_engine.time_announcement_format = fmt
                self.assertEqual(tuple(n for n in self.window._time_announcement_names(stamp) if n.endswith('.mp3')), names)
                self.assertEqual(self.find(stamp, '', d, diagnostic=True), str(expected))

    def test_failure_distinguishes_permissions_from_absence_without_reading_audio(self):
        with tempfile.TemporaryDirectory() as d:
            missing = str(Path(d) / 'ausente')
            with patch('os.listdir', side_effect=PermissionError(errno.EACCES, 'fixture')):
                with self.assertLogs('programme', level='ERROR') as log:
                    self.assertEqual(self.find(self.now, d, missing, diagnostic=True), '')
            line = log.output[0]
            for marker in ('Onda de prueba', '23:00:00', 'h23m00.mp3', 'h11m00.mp3', 'PermissionError', 'FileNotFoundError'):
                self.assertIn(marker, line)

    def test_manual_lookup_remains_silent(self):
        with tempfile.TemporaryDirectory() as d, patch.object(hourly_lookup_diag, 'describe_lookup_failure') as report:
            self.assertEqual(self.find(self.now, d), '')
            report.assert_not_called()
