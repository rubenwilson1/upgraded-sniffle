"""Exercise the actual export controls in Qt and inspect the saved formats."""
import ast
import os
import subprocess
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile
import xml.etree.ElementTree as ET

if sys.platform!='win32':
    os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from PySide6.QtCore import Qt
from PySide6.QtGui import QAction,QAccessible,QKeySequence
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication,QFileDialog,QListWidget,QMainWindow,QMessageBox,QPushButton,QVBoxLayout,QWidget
from playlist_export import FILTER as PLAYLIST_EXPORT_FILTER, FORMATS, W, resolve_destination as export_destination, write_playlist as write_playlist_export


class PlaylistExport(unittest.TestCase):
    def test_three_formats_from_controls_keep_selected_deck_and_original_state(self):
        root=Path(__file__).resolve().parents[1]
        if os.environ.get('SRB_EXPORT_QT_ISOLATED') != '1':
            # The keyboard shortcut needs an active Qt window. Unrelated dialogs
            # from the discovery process can steal it on a Windows runner.
            proof=subprocess.run([sys.executable,'-m','unittest',
                'native_audio.test_playlist_export.PlaylistExport.'
                'test_three_formats_from_controls_keep_selected_deck_and_original_state','-v'],
                cwd=root, env=dict(os.environ,SRB_EXPORT_QT_ISOLATED='1',PYTHONIOENCODING='utf-8'),
                capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=25)
            self.assertEqual(proof.returncode,0,proof.stdout+'\n'+proof.stderr)
            self.assertIn('PASS exportar lista TXT/PDF/Word:',proof.stdout)
            print(proof.stdout.strip(),flush=True)
            return
        app=QApplication.instance() or QApplication([])
        tree=ast.parse((root/'main_app.py').read_text(encoding='utf-8'))
        klass=next(item for item in tree.body if isinstance(item,ast.ClassDef) and item.name=='RadioAutomationMainWindow')
        names={'_remember_playlist_export_target','_playlist_export','_playlist_entries'}
        methods=[item for item in klass.body if isinstance(item,ast.FunctionDef) and item.name in names]
        speech=[]
        namespace=dict(globals(),accessibility=type('Speech',(),{'speak_player':staticmethod(lambda text,**_:speech.append(text))}))
        exec(compile(ast.Module(body=methods,type_ignores=[]),'playlist export','exec'),namespace)
        shell=type('Shell',(QMainWindow,),{name:namespace[name] for name in names})();self.addCleanup(shell.close)
        body=QWidget();layout=QVBoxLayout(body);shell.setCentralWidget(body)
        for name,label,entry in (('deck_principal_list','Principal','Noche de radio.mp3'),
                                 ('deck_sintonias_list','Sintonías','Apertura.mp3'),
                                 ('deck_auxiliar_list','Auxiliar','Cuña especial.mp3')):
            deck=QListWidget();deck.deck_title=label;setattr(shell,name,deck);layout.addWidget(deck)
            deck.addItem(label);deck.item(0).setData(Qt.UserRole,entry);deck.setCurrentRow(0)
        shell._playlist_export_target=shell.deck_principal_list
        shell._get_playlist_items=lambda:['Noche de radio.mp3','[SILENCIO:4]','https://lab.test/media?token=private-example']
        shell._playlist_file='original.m3u';shell._playlist_saved=('old',)
        app.focusChanged.connect(shell._remember_playlist_export_target)
        self.addCleanup(lambda:app.focusChanged.disconnect(shell._remember_playlist_export_target))
        init=next(item for item in klass.body if isinstance(item,ast.FunctionDef) and item.name=='__init__')
        button_nodes=[item for item in init.body if ast.unparse(item).startswith('self.btn_playlist_export')]
        exec(compile(ast.Module(body=button_nodes,type_ignores=[]),'export button','exec'),dict(namespace,self=shell))
        button=shell.btn_playlist_export;layout.addWidget(button)
        tab_nodes=[item for item in init.body if ast.unparse(item).startswith('self.setTabOrder(self.deck_')]
        exec(compile(ast.Module(body=tab_nodes,type_ignores=[]),'player tab order','exec'),dict(namespace,self=shell))
        bar=next(item for item in klass.body if isinstance(item,ast.FunctionDef) and item.name=='_create_menu_bar')
        action_node=next(item for item in bar.body if isinstance(item,ast.Expr) and "QKeySequence('Ctrl+Shift+E')" in ast.unparse(item))
        sub=shell.menuBar().addMenu('Lista').addMenu('Gestionar listas')
        exec(compile(ast.Module(body=[action_node],type_ignores=[]),'export menu','exec'),dict(namespace,self=shell,files_menu=sub))
        # The user is exercising a WindowShortcut. On a hosted Windows runner
        # the OS can reject foreground activation from a background process.
        # Set this shell as Qt's active window and verify its deck has real
        # keyboard focus before testing; do not invoke the action directly.
        shell.show()
        shell.activateWindow()
        QApplication.setActiveWindow(shell)
        app.processEvents()
        self.assertIs(app.activeWindow(),shell)
        self.assertEqual(QAccessible.queryAccessibleInterface(button).text(QAccessible.Text.Name),'Exportar lista')
        self.assertEqual(button.focusPolicy(), Qt.NoFocus)
        principal, jingles, aux = shell.deck_principal_list, shell.deck_sintonias_list, shell.deck_auxiliar_list
        principal.setFocus(Qt.TabFocusReason)
        app.processEvents()
        for wanted in (jingles, aux, principal):
            QTest.keyClick(app.focusWidget(), Qt.Key_Tab)
            self.assertIs(app.focusWidget(), wanted)
        for wanted in (aux, jingles, principal):
            QTest.keyClick(app.focusWidget(), Qt.Key_Backtab, Qt.ShiftModifier)
            self.assertIs(app.focusWidget(), wanted)
        print('PASS recorrido reversible: Principal, Sintonías y Auxiliar, sin Exportar en Tab',flush=True)
        with TemporaryDirectory() as folder:
            work=Path(folder)
            cases=(('txt',shell.deck_sintonias_list,'Sintonías'),('pdf',shell.deck_auxiliar_list,'Auxiliar'),
                   ('docx',shell.deck_principal_list,'Principal'))
            for ext,deck,title in cases:
                wanted=dict(FORMATS)[ext]
                with patch.object(QFileDialog,'getSaveFileName',return_value=(str(work/ext),wanted)) as pick:
                    deck.setFocus(Qt.TabFocusReason)
                    app.processEvents()
                    self.assertIs(app.focusWidget(),deck)
                    if ext=='txt':
                        QTest.keyClick(deck,Qt.Key_E,Qt.ControlModifier|Qt.ShiftModifier)
                    elif ext=='pdf':
                        QTest.mouseClick(button,Qt.LeftButton)
                        self.assertIs(app.focusWidget(),deck)
                    else:
                        action=sub.actions()[0]
                        self.assertEqual(action.text(),'Exportar lista…')
                        sub.popup(shell.mapToGlobal(shell.rect().topLeft()))
                        app.processEvents()
                        sub.setActiveAction(action)
                        QTest.keyClick(sub,Qt.Key_Return)
                    pick.assert_called_once()
                    self.assertIn(title,pick.call_args.args[1])
                    self.assertEqual(pick.call_args.args[3],PLAYLIST_EXPORT_FILTER)
            self.assertEqual((work/'txt.txt').read_text(encoding='utf-8-sig'),'1. Apertura\n')
            self.assertTrue((work/'pdf.pdf').read_bytes().startswith(b'%PDF-'))
            with ZipFile(work/'docx.docx') as msword:
                xml=ET.fromstring(msword.read('word/document.xml'))
                self.assertEqual([x.text for x in xml.iter(f'{{{W}}}t')],['Lista Principal','1. Noche de radio','2. Silencio','3. Audio en línea'])
                self.assertNotIn(b'private-example',msword.read('word/document.xml'))
            with patch.object(QFileDialog,'getSaveFileName',return_value=('','')):
                self.assertFalse(shell._playlist_export())
            old=(work/'docx.docx').read_bytes()
            with patch.object(QFileDialog,'getSaveFileName',return_value=(str(work/'docx.txt'),dict(FORMATS)['docx'])),\
                 patch.object(QMessageBox,'question',return_value=QMessageBox.No) as confirmation:
                self.assertFalse(shell._playlist_export());confirmation.assert_called_once()
            self.assertEqual((work/'docx.docx').read_bytes(),old)
            self.assertEqual(speech[-3:],['Lista Sintonías exportada a TXT: 1 pista','Lista Auxiliar exportada a PDF: 1 pista','Lista Principal exportada a Word: 3 pistas'])
            self.assertEqual(shell._playlist_file,'original.m3u')
            self.assertEqual(shell._playlist_saved,('old',))
            self.assertTrue(all(deck.count()==1 and deck.currentRow()==0 for _,deck,_ in cases))
            self.assertFalse(list(work.glob('.srb-playlist-*')))
            print('PASS exportar lista TXT/PDF/Word: teclado, último reproductor, archivos y estado intacto',flush=True)

    def test_multipage_pdf_and_full_docx_include_every_entry(self):
        app=QApplication.instance() or QApplication([])
        entries=[f'Título {n:03d} & noche.mp3' for n in range(1,146)]
        with TemporaryDirectory() as folder:
            root=Path(folder)
            write_playlist_export(root/'long.pdf','pdf',entries,'Principal')
            write_playlist_export(root/'long.docx','docx',entries,'Principal')
            import re
            width=len(re.findall(rb'/Type\s*/Page\b',(root/'long.pdf').read_bytes()))
            self.assertGreater(width,1)
            with ZipFile(root/'long.docx') as file:
                xml=ET.fromstring(file.read('word/document.xml'))
                self.assertEqual([x.text for x in xml.iter(f'{{{W}}}t')],['Lista Principal']+[f'{n}. Título {n:03d} & noche' for n in range(1,146)])
