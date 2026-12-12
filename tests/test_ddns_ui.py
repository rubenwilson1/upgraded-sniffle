import os
import sys
import unittest
from unittest.mock import patch

if sys.platform != 'win32':
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QLineEdit
from ddns_ui import DdnsPage, ProviderDialog


class DdnsUiTests(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])

    def test_provider_fields_label_keyboard_and_masked_secret(self):
        dlg = ProviderDialog(None)
        self.addCleanup(dlg.close)
        dlg.show()
        self.app.processEvents()
        self.assertTrue(dlg.host.isVisible())
        dlg.kind.setFocus()
        for _ in range(3):
            QTest.keyClick(dlg.kind, Qt.Key.Key_Down)
        self.assertEqual(dlg.kind.currentData(), 'cpanel_url')
        self.assertFalse(dlg.host.isVisible())
        self.assertEqual(dlg.secret.echoMode(), QLineEdit.EchoMode.Password)
        self.assertEqual(dlg.secret.accessibleName(), 'URL privada de actualización HTTPS')
        dlg.name.setText('Radio de prueba')
        dlg.secret.setText('https://fixture.invalid/cpanelwebcall/fixture-token')
        dlg.minutes.setText('1')
        with patch('ddns_profile.protect_secret', return_value='fixture-blob') as protect:
            box = dlg.findChild(QDialogButtonBox)
            QTest.mouseClick(box.button(QDialogButtonBox.StandardButton.Ok), Qt.MouseButton.LeftButton)
        protect.assert_called_once()
        self.assertEqual(dlg.provider['minutes'], 1)
        self.assertEqual(dlg.provider['secret_dpapi'], 'fixture-blob')
        self.assertFalse(dlg.provider['enabled'])
        self.assertEqual(dlg.secret.text(), '')

    def test_page_keeps_secret_out_of_list_and_updates_status_in_place(self):
        status = {}
        rows = [dict(name='Fixture', id='id', kind='cpanel_url', enabled=True, minutes=1,
                     secret_dpapi='fixture-private')]
        widget = DdnsPage(rows, lambda: status)
        self.addCleanup(widget.close)
        widget.show()
        self.app.processEvents()
        self.assertIn('Pendiente', widget.list.item(0).text())
        self.assertNotIn('fixture-private', widget.list.item(0).text())
        status['id'] = 'Respuesta recibida'
        widget._update_statuses()
        self.assertIn('Respuesta recibida', widget.list.currentItem().text())
        self.assertIsNot(rows[0], widget.providers[0])
