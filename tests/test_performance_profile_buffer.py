import ast
import os
from pathlib import Path
from types import SimpleNamespace
import unittest

from audio_buffer import (LOCAL_PLAYBACK_BUFFER_OPTIONS_MS, LOCAL_PLAYBACK_BUFFER_PRESETS,
                          LOCAL_PLAYBACK_BUFFER_BY_PROFILE, load_local_playback_buffer_ms)

ROOT = Path(__file__).resolve().parents[1]


class PerformanceProfileBufferTests(unittest.TestCase):
    def test_migrate_only_retired_local_choice_and_keep_custom_buffers(self):
        self.assertEqual(LOCAL_PLAYBACK_BUFFER_OPTIONS_MS, (50, 75, 100, 150, 200, 250, 500, 1000, 2000))
        self.assertEqual(load_local_playback_buffer_ms({}), 100)
        self.assertEqual(load_local_playback_buffer_ms({'audio_buffer_ms': 25}), 50)
        self.assertEqual(load_local_playback_buffer_ms({'audio_buffer_ms': 500}), 100)
        for ms in LOCAL_PLAYBACK_BUFFER_OPTIONS_MS:
            self.assertEqual(load_local_playback_buffer_ms({'audio_buffer_ms': ms, 'local_latency_v2': True}), ms)

    def test_python_ui_sets_each_preset_and_does_not_replace_saved_buffer_on_open(self):
        if os.name != 'nt':
            os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtWidgets import QApplication, QWidget, QFormLayout, QComboBox, QCheckBox
        from PySide6.QtTest import QTest
        from PySide6.QtCore import Qt
        app = QApplication.instance() or QApplication([])
        tree = ast.parse((ROOT / 'main_app.py').read_text(encoding='utf-8'))
        owner = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'AudioSettingsDialog')
        method = next(n for n in owner.body if isinstance(n, ast.FunctionDef) and n.name == '__init__')
        start = next(i for i,n in enumerate(method.body) if isinstance(n, ast.Assign) and ast.unparse(n.targets[0]) == 'tab_performance')
        end = next(i for i,n in enumerate(method.body[start:], start) if isinstance(n, ast.Expr) and ast.unparse(n).startswith('performance_layout.addRow(self.chk_audio_mmcss'))
        fixture = compile(ast.Module(body=method.body[start:end+1], type_ignores=[]), 'performance UI', 'exec')
        view = SimpleNamespace()
        scope = {**globals(), **locals(), 'self': view, 'audio_config': SimpleNamespace(
            audio_buffer_ms=75, performance_profile='balanced', audio_mmcss_enabled=False)}
        exec(fixture, scope)
        self.assertEqual(view.combo_audio_buffer.currentData(), 75)
        self.assertEqual([view.combo_audio_buffer.itemData(i) for i in range(view.combo_audio_buffer.count())], list(LOCAL_PLAYBACK_BUFFER_OPTIONS_MS))
        p = view.combo_performance_profile
        self.assertEqual([p.itemText(i) for i in range(p.count())], ['Bajo consumo', 'Equilibrado', 'Alto consumo', 'Agresivo'])
        for i, (_, _, ms) in enumerate(LOCAL_PLAYBACK_BUFFER_PRESETS):
            p.setCurrentIndex((i + 1) % p.count())
            p.setCurrentIndex(i)
            self.assertEqual(view.combo_audio_buffer.currentData(), ms)
        self.assertEqual(p.currentData(), 'aggressive')
        QTest.keyClick(p, Qt.Key_Up)
        self.assertEqual(view.combo_audio_buffer.currentData(), 100)
        app.processEvents()

    def test_native_shell_settings_match(self):
        cpp = (ROOT / 'gui/srb_shell.cpp').read_text(encoding='utf-8')
        self.assertIn('{50, 75, 100, 150, 200, 250, 500, 1000, 2000}', cpp)
        for text, key, _ in LOCAL_PLAYBACK_BUFFER_PRESETS:
            self.assertIn(f'perf_profile->addItem(tr("{text}"), QStringLiteral("{key}"))', cpp)
        for key, ms in (('low', 200), ('high', 100), ('aggressive', 50)):
            self.assertIn(f'k == QStringLiteral("{key}") ? {ms}', cpp)
        self.assertIn('? 50 : 150', cpp)
