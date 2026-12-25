import datetime as dt
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

if sys.platform != 'win32':
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QDialogButtonBox, QMessageBox, QPushButton

from programme_exclusions import ExclusionsDialog, ScopedRuleDialog, excluded, publicidad_minute_excluded
from publicidad import first_pending_publicidad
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

    def test_publicidad_minutes_precise_date_and_keyboard_roundtrip(self):
        root = Path(__file__).resolve().parents[1]
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen')
        env['PYTHONPATH'] = os.pathsep.join(filter(None, (str(root), env.get('PYTHONPATH'))))
        # Modal dialog keyboard callbacks must not share the Qt event queue with
        # previous full application tests or their deferred widget cleanup.
        result = subprocess.run([sys.executable, '-X', 'faulthandler', str(Path(__file__).resolve())],
                                cwd=root, env=env, capture_output=True, text=True,
                                encoding='utf-8', errors='replace', timeout=25)
        self.assertEqual(result.returncode, 0, result.stdout + '\n' + result.stderr)
        self.assertIn('PASS publicidad date, minute and keyboard roundtrip', result.stdout)

    def _assert_publicidad_minutes_precise_date_and_keyboard_roundtrip(self):
        legacy = {'hours': [2], 'days': [6], 'dates': ['2026-12-27']}
        editor = ExclusionsDialog(None, 'Publicidad', legacy, allow_minutes=True)
        editor.show()
        self.app.processEvents()
        failures = []
        def enter():
            rule = self.app.activeModalWidget()
            try:
                self.assertIsInstance(rule, ScopedRuleDialog)
                rule.scope.setFocus()
                QTest.keyClick(rule.scope, Qt.Key_End)
                for field, value in zip(rule.date.fields, ('24', '12', '2026')):
                    field.setFocus(); QTest.keyClicks(field, value)
                rule.span.setFocus(); QTest.keyClick(rule.span, Qt.Key_End)
                QTest.keyClick(rule.span, Qt.Key_Tab)
                self.assertIs(rule.focusWidget(), rule.minutes)
                self.assertEqual(rule.minutes.accessibleName(), 'Minutos de cada hora (00 a 59, separados por comas)')
                QTest.keyClicks(rule.minutes, '25')
                self.assertIn('2026-12-24; minutos 25 de cada hora', rule.summary.accessibleName())
                snap = os.environ.get('SRB_PUBLICIDAD_MINUTES_SNAPSHOT')
                if snap:
                    self.app.processEvents(); rule.grab().save(snap)
                ok = rule.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok)
                ok.setFocus(); QTest.keyClick(ok, Qt.Key_Space)
            except Exception as exc:
                failures.append(exc)
                rule.reject()
        add = next(b for b in editor.findChildren(QPushButton) if b.text() == 'Añadir regla…')
        QTimer.singleShot(0, enter)
        add.setFocus(); QTest.keyClick(add, Qt.Key_Space)
        if failures:
            raise failures[0]
        save = editor.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok)
        save.setFocus(); QTest.keyClick(save, Qt.Key_Space)
        self.assertEqual(editor.result(), QDialog.Accepted)
        saved = editor.result_config
        self.assertEqual({k:saved[k] for k in legacy}, legacy)
        self.assertFalse(excluded(dt.datetime(2026,12,24,12,25), saved))
        self.assertTrue(publicidad_minute_excluded(dt.datetime(2026,12,24,12,25), saved))
        self.assertFalse(publicidad_minute_excluded(dt.datetime(2027,12,24,12,25), saved))
        self.assertFalse(publicidad_minute_excluded(dt.datetime(2026,12,24,12,55), saved))
        other = dict(_publicidad=True, _publicidad_scheduled_at=dt.datetime(2026,12,24,11,55))
        suppressed = dict(_publicidad=True, _publicidad_scheduled_at=dt.datetime(2026,12,24,12,25))
        self.assertIs(first_pending_publicidad([suppressed,other], now=dt.datetime(2026,12,24,12,25),
                                               exclusions=saved, expired=lambda ev: False), other)
        reopened = ExclusionsDialog(None, 'Publicidad', saved, allow_minutes=True)
        self.assertTrue(any('2026-12-24; minutos 25' in reopened.items.item(i).text()
                            for i in range(reopened.items.count())))
        ordinary = ScopedRuleDialog(None,{},date_fields=True)
        self.assertEqual(ordinary.span.count(),2)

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


if __name__ == '__main__':
    suite = unittest.TestSuite([ScopedEditors('_assert_publicidad_minutes_precise_date_and_keyboard_roundtrip')])
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if result.wasSuccessful():
        print('PASS publicidad date, minute and keyboard roundtrip', flush=True)
    raise SystemExit(0 if result.wasSuccessful() else 1)
