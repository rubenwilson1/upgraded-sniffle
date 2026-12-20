"""The Filler preview keeps its content, keyboard route, and save semantics."""
import unittest
from unittest.mock import patch
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
import publicidad
from publicidad_ui import PublicidadPanel


class FillerPreviewDeferred(unittest.TestCase):
    def test_keyboard_selection_builds_current_preview_once_without_saving(self):
        app=QApplication.instance() or QApplication([])
        config=dict(spots=[],times=[dict(name='Fixture Pase',days='1,3',time='23:45:00')],
                    block=dict(actions=[]),fillers=[],general=['Carpeta de prueba'])
        changes=[]
        with patch.object(publicidad,'filler_sync',wraps=publicidad.filler_sync) as sync:
            panel=PublicidadPanel(None,config,lambda:changes.append(True),mode='rellenos')
            panel.resize(720,380);panel.show();panel.activateWindow();app.processEvents()
            try:
                tabs=panel._sync_tabs;tabs.tabBar().setFocus();app.processEvents()
                self.assertEqual(panel.sync.count(),0)
                sync.assert_not_called()
                QTest.keyClick(tabs.tabBar(),Qt.Key_Right);app.processEvents()
                self.assertEqual(panel.sync.count(),2)
                self.assertIs(app.focusWidget(),tabs.tabBar())
                self.assertEqual(panel.sync.accessibleName(),'Sincronización de rellenos con los horarios de publicidad')
                self.assertIn('Carpeta de prueba',panel.sync.item(0).text())
                self.assertEqual(len(sync.call_args_list),1)
                self.assertEqual(changes,[])
                QTest.keyClick(tabs.tabBar(),Qt.Key_Right);app.processEvents()
                panel.general_field.setText('Carpeta sintética nueva');app.processEvents()
                self.assertEqual(len(sync.call_args_list),1)
                self.assertEqual(changes,[True])
                QTest.keyClick(tabs.tabBar(),Qt.Key_Left);app.processEvents()
                self.assertIn('Carpeta sintética nueva',panel.sync.item(0).text())
                self.assertEqual(len(sync.call_args_list),2)
                QTest.keyClick(tabs.tabBar(),Qt.Key_Left);QTest.keyClick(tabs.tabBar(),Qt.Key_Right);app.processEvents()
                self.assertEqual(len(sync.call_args_list),2)
            finally:
                panel.close()

    def test_weekly_preview_keeps_dated_names_and_deduplicates_folders(self):
        rows=[dict(name='Pase',days='1',time='20:30:00'),dict(name='Otro',days='1',time='13:00:00')]
        shared=dict(days=[0],start='20:00',end='21:00')
        profiles=[dict(name='A',windows=[shared],blocks=['Pase'],dates=['2026-12-25'],folders=['Música','Música']),
                  dict(name='B',windows=[shared],folders=['Música','Especial'])]
        self.assertEqual(publicidad.filler_sync(rows,profiles,['General']),[
            'Pase, lunes 20:30:00: relleno A [solo fechas: 2026-12-25], B (Música | Especial)',
            'Otro, lunes 13:00:00: relleno general (General)',
        ])
