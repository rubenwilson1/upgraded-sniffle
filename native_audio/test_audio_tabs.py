"""Exercise the settings tab hierarchy without opening any audio device."""
import ast
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest

if sys.platform != 'win32':
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QTabWidget, QWidget

ROOT = Path(__file__).resolve().parents[1]


class AudioTabsTests(unittest.TestCase):
    def test_nested_routes_and_keyboard(self):
        app = QApplication.instance() or QApplication([])
        tree = ast.parse((ROOT / 'main_app.py').read_text(encoding='utf-8'))
        settings = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'AudioSettingsDialog')
        init = next(n for n in settings.body if isinstance(n, ast.FunctionDef) and n.name == '__init__')
        prefixes = ('output_tabs.addTab(', 'entradas_tabs.addTab(', 'audio_tabs = ', 'audio_tabs.setAccessibleName(',
                    'audio_tabs.addTab(', 'audio_tabs.insertTab(', 'self.tabs.addTab(audio_tabs,', 'self.tabs.addTab(system_tabs,',
                    'self.tabs.tabBar().moveTab(')
        relevant = [n for n in init.body if ast.unparse(n).startswith(prefixes)]
        direct_calls={n.value for n in relevant if isinstance(n,ast.Expr)}
        relevant += [ast.copy_location(ast.Expr(value=n),n) for n in ast.walk(init)
                     if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                     and n.func.attr == 'addTab' and isinstance(n.func.value, ast.Name)
                     and n.func.value.id == 'audio_tabs' and n not in direct_calls]
        relevant.sort(key=lambda n:n.lineno)
        top = QTabWidget()
        scope = {name: QTabWidget() for name in ('output_tabs', 'entradas_tabs', 'system_tabs', 'processor_tabs')}
        scope.update({name: QWidget() for name in ('tab_outputs', 'routing', 'preview_tab', 'tab_mics', 'tab_lines', 'processor_page', 'tab_att', 'tab_rec')})
        scope.update(QTabWidget=QTabWidget, self=SimpleNamespace(tabs=top, recording_schedule_panel=QWidget()),ui_text=lambda text:text)
        exec(compile(ast.Module(body=relevant, type_ignores=[]), 'settings_tabs', 'exec'), scope)
        audio, inputs, outputs = (scope[n] for n in ('audio_tabs', 'entradas_tabs', 'output_tabs'))
        def labels(tabs):
            return [tabs.tabText(i) for i in range(tabs.count())]
        self.assertEqual(labels(top), ['Sistema', 'Audio'])
        self.assertEqual(labels(audio), ['Entradas', 'Salidas', 'Ducking', 'Servicios de Radio Procesor', 'Grabador local', 'Grabación automática'])
        self.assertIs(audio.widget(4),scope['tab_rec'])
        self.assertIs(audio.widget(5),scope['self'].recording_schedule_panel)
        self.assertEqual(labels(inputs), ['Micrófonos', 'Líneas de Entrada'])
        self.assertEqual(labels(outputs), ['Dispositivos', 'Enrrutado', 'Preescucha'])
        self.assertEqual(audio.accessibleName(), 'Apartados de Audio')
        top.setCurrentIndex(0)
        top.show()
        top.tabBar().setFocus()
        QTest.keyClick(top.tabBar(), Qt.Key_Right)
        self.assertIs(top.currentWidget(), audio)
        audio.tabBar().setFocus()
        QTest.keyClick(audio.tabBar(), Qt.Key_Right)
        self.assertIs(audio.currentWidget(), outputs)
        outputs.tabBar().setFocus()
        QTest.keyClick(outputs.tabBar(), Qt.Key_Right)
        self.assertIs(outputs.currentWidget(), scope['routing'])
        QTest.keyClick(outputs.tabBar(), Qt.Key_Right)
        self.assertIs(outputs.currentWidget(), scope['preview_tab'])
        if os.environ.get('SRB_AUDIO_TABS_PREVIEW'):
            top.resize(580, 180)
            app.processEvents()
            top.grab().save(os.environ['SRB_AUDIO_TABS_PREVIEW'])
        top.close()
