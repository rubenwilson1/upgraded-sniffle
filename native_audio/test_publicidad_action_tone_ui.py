"""Publicidad editor: choose DTMF/MF with a normal accessible combo box."""
from copy import deepcopy
import os
import sys
import unittest
from unittest.mock import patch

if sys.platform!='win32':
    os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from PySide6.QtCore import Qt
from PySide6.QtGui import QAccessible
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication,QComboBox,QDialogButtonBox
from publicidad_ui import PublicidadPanel,Table


class PublicidadActionToneUI(unittest.TestCase):
    def test_keyboard_selects_both_tones_and_keeps_saved_destinations(self):
        app=QApplication.instance() or QApplication([])
        actions=[dict(kind='MF',value='25;55',after='closing',time='02:30')]
        data=dict(spots=[],times=[],block=dict(actions=actions))
        saves=[]
        pane=PublicidadPanel(None,data,lambda:saves.append(deepcopy(actions)))
        self.addCleanup(pane.close)
        pane.show();app.processEvents()
        def drive(mode):
            def inspector(dialog):
                dialog.show();app.processEvents()
                combo=dialog.fields['kind']
                self.assertIsInstance(combo,QComboBox)
                self.assertEqual(combo.accessibleName(),'Tipo de tono')
                iface=QAccessible.queryAccessibleInterface(combo)
                self.assertEqual(iface.role(),QAccessible.Role.ComboBox)
                roles=[label.text(QAccessible.Text.Name).rstrip(': ') for label,kind in iface.relations()
                       if kind & QAccessible.RelationFlag.Label]
                self.assertIn('Tipo de tono',roles)
                self.assertEqual([(combo.itemText(i),combo.itemData(i)) for i in range(combo.count())],
                                 [('DTMF','DTMF'),('MF','MF')])
                box=dialog.findChild(QDialogButtonBox)
                field=dialog.fields['value']
                combo.setFocus(Qt.TabFocusReason)
                if mode=='edit':
                    self.assertEqual(combo.currentData(),'MF')
                    self.assertEqual(field.text(),'25;55')
                    self.assertIn('Hz',field.accessibleDescription())
                    self.assertTrue(dialog.fields['time'].isEnabled())
                    if path:=os.getenv('SRB_AD_TONE_SHOT'):
                        self.assertTrue(dialog.grab().save(path))
                    QTest.keyClick(combo,Qt.Key_Up)
                    self.assertEqual(combo.currentData(),'DTMF')
                    field.setText('45')
                else:
                    self.assertEqual(combo.currentData(),'DTMF')
                    QTest.keyClick(combo,Qt.Key_Down)
                    self.assertEqual(combo.currentData(),'MF')
                    self.assertIn('Hz',field.accessibleDescription())
                    self.assertFalse(dialog.fields['time'].isEnabled())
                    field.setText('25;55')
                box.button(box.StandardButton.Cancel if mode=='cancel' else box.StandardButton.Ok).click()
                return dialog.result()
            with patch.object(Table,'exec',inspector):
                pane.modify('actions','edit' if mode=='edit' else 'add')
        drive('cancel')
        self.assertEqual(saves,[])
        drive('edit')
        self.assertEqual(actions[0],dict(kind='DTMF',value='45',after='closing',time='02:30'))
        drive('add')
        self.assertEqual(actions[1],dict(kind='MF',value='25;55',after=1,time=''))
        self.assertEqual(len(saves),2)
        print('PASS Publicidad Acciones: cuadro combinado DTMF/MF, teclado y posiciones conservadas',flush=True)
