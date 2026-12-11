import ast
import os
import sys
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

if sys.platform != 'win32':
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QListWidget, QMainWindow, QMessageBox, QPushButton, QVBoxLayout, QWidget
from playlist_text import write_playlist_text


class PlaylistExportUI(unittest.TestCase):
    def test_keyboard_and_button_export_active_list_without_mutating_it(self):
        app = QApplication.instance() or QApplication([])
        tree = ast.parse(Path(__file__).resolve().parents[1].joinpath('main_app.py').read_text(encoding='utf-8'))
        cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'RadioAutomationMainWindow')
        names = {'_remember_txt_export_target', '_playlist_export_txt', '_playlist_entries'}
        methods = [m for m in cls.body if isinstance(m, ast.FunctionDef) and m.name in names]
        speech = []
        namespace = dict(globals(), accessibility=type('Speech', (), {'speak_player': staticmethod(lambda text, **kw: speech.append(text))}))
        exec(compile(ast.Module(body=methods,type_ignores=[]),'main_export_extract','exec'),namespace)
        shell = type('Shell',(QMainWindow,),{name:namespace[name] for name in names})()
        self.addCleanup(shell.close)
        area = QWidget(); layout = QVBoxLayout(area); shell.setCentralWidget(area)
        for attr,title in (('deck_principal_list','Principal'),('deck_sintonias_list','Sintonías'),('deck_auxiliar_list','Auxiliar')):
            deck = QListWidget(); deck.deck_title = title; layout.addWidget(deck); setattr(shell,attr,deck)
            deck.addItem(title); deck.item(0).setData(Qt.UserRole,title+'.mp3')
        shell._txt_export_target = shell.deck_principal_list
        shell._get_playlist_items = lambda: ['Principal.mp3']
        shell._playlist_file = 'unchanged.m3u'
        app.focusChanged.connect(shell._remember_txt_export_target)
        self.addCleanup(lambda: app.focusChanged.disconnect(shell._remember_txt_export_target))
        init = next(m for m in cls.body if isinstance(m,ast.FunctionDef) and m.name=='__init__')
        button_nodes=[n for n in init.body if isinstance(n,(ast.Assign,ast.Expr)) and ast.unparse(n).startswith('self.btn_playlist_txt')]
        exec(compile(ast.Module(body=button_nodes,type_ignores=[]),'button_extract','exec'),dict(namespace,self=shell))
        button=shell.btn_playlist_txt; layout.addWidget(button)
        menu_fn = next(m for m in cls.body if isinstance(m,ast.FunctionDef) and m.name=='_create_menu_bar')
        action_node = next(n for n in menu_fn.body if isinstance(n,ast.Expr) and 'shortcut=QKeySequence(\'Ctrl+Shift+E\')' in ast.unparse(n))
        menu=shell.menuBar().addMenu('Lista').addMenu('Gestionar listas')
        exec(compile(ast.Module(body=[action_node],type_ignores=[]),'action_extract','exec'),dict(namespace,self=shell,files_menu=menu))
        shell.show(); shell.activateWindow(); app.processEvents()
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            with patch.object(QFileDialog,'getSaveFileName',return_value=(str(root/'selected'),'')) as dialog:
                shell.deck_sintonias_list.setFocus(); app.processEvents()
                QTest.keyClick(shell.deck_sintonias_list,Qt.Key_E,Qt.ControlModifier | Qt.ShiftModifier)
                dialog.assert_called_once(); self.assertIn('Sintonías',dialog.call_args.args[1])
                self.assertEqual((root/'selected.txt').read_text(encoding='utf-8-sig'),'1. Sintonías\n')
            with patch.object(QFileDialog,'getSaveFileName',return_value=(str(root/'other.txt'),'')) as dialog:
                shell.deck_auxiliar_list.setFocus(); app.processEvents(); button.setFocus()
                self.assertEqual(button.accessibleName(),'Exportar lista a TXT')
                QTest.keyClick(button,Qt.Key_Space)
                dialog.assert_called_once(); self.assertIn('Auxiliar',dialog.call_args.args[1])
                self.assertEqual((root/'other.txt').read_text(encoding='utf-8-sig'),'1. Auxiliar\n')
            self.assertEqual(shell._playlist_file,'unchanged.m3u')
            self.assertEqual(shell.deck_auxiliar_list.count(),1)
            self.assertEqual(len(speech),2)
            if os.environ.get('SRB_TXT_SCREENSHOT'):
                shell.resize(560,400); app.processEvents(); shell.grab().save(os.environ['SRB_TXT_SCREENSHOT'])
