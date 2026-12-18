import datetime as dt
import os
import sys
import unittest
from unittest.mock import patch

if sys.platform != 'win32':
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from programme_exclusions import ExclusionsDialog, ScopedRuleDialog, excluded
from podcast_fades_ui import FeedFadeRuleDialog


class ScopedEditors(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_authored_scope_and_legacy_rule_compatibility_preview(self):
        legacy = {'hours':[2], 'days':[], 'dates':[]}
        editor = ExclusionsDialog(None,'Publicidad',legacy,recurring={(4,10),(4,11)})
        def friday(dialog):
            dialog.days[4].setChecked(True)
            dialog.span.setCurrentIndex(1)
            dialog.hours.setText('10')
            dialog.reason.setText('Franja del directo')
            dialog._validate()
            snap = os.environ.get('SRB_SCOPED_SNAPSHOT')
            if snap:
                dialog.show(); self.app.processEvents(); dialog.grab().save(snap)
            return QDialog.Accepted
        with patch.object(ScopedRuleDialog,'exec',friday):
            editor._edit(-1)
        self.assertEqual(editor.legacy_hours,[2])
        with patch.object(QMessageBox,'question',return_value=QMessageBox.No):
            editor._validate()
        self.assertEqual(editor.result(),QDialog.Rejected)
        with patch.object(QMessageBox,'question',return_value=QMessageBox.Yes):
            editor._validate()
        self.assertEqual(editor.result(),QDialog.Accepted)
        self.assertTrue(excluded(dt.datetime(2026,12,18,10),editor.result_config))
        self.assertFalse(excluded(dt.datetime(2026,12,18,11),editor.result_config))
        self.assertIn(4,editor.result_config['days'])  # safe older version
        self.assertEqual(legacy,{'hours':[2],'days':[],'dates':[]})

    def test_feed_rule_editor_does_not_fetch_and_keeps_explicit_zero(self):
        editor = FeedFadeRuleDialog(None,{},dict(**{'in':.1,'out':.2}),set())
        editor.name.setText('Informativo RSS')
        editor.url.setText('https://example.invalid/rss')
        editor.fields['out'].setValue(0)
        editor._validate()
        self.assertEqual(editor.result(),QDialog.Accepted)
        self.assertEqual(editor.rule['out'],0)
        snap = os.environ.get('SRB_FEED_SNAPSHOT')
        if snap:
            editor.show(); self.app.processEvents(); editor.grab().save(snap)
