import datetime as dt
import os
from pathlib import Path
import tempfile
import sys
import unittest

# On Windows keep the native plugin for the shared desktop-hotkey tests.
if sys.platform != 'win32':
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import Qt
from PySide6.QtGui import QAccessible
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton

import presentador as p
from presentador_ui import PresenterRuleDialog, _SlotProfileDialog


def franja(start='08:00', end='12:00', **kw):
    return dict(days=[0], start=start, end=end, **kw)


class PresenterContentTests(unittest.TestCase):
    def test_migration_exact_partial_and_defaults(self):
        r = p.new_rule('Leda')
        r['schedules'] = [franja(), franja('12:00', '16:00')]
        with tempfile.TemporaryDirectory() as root:
            paths = {}
            for kind in ('usual', 'morning', 'partial', 'usual_bed', 'bed', 'own', 'speaker'):
                folder = Path(root) / kind
                folder.mkdir()
                path = folder / 'track.wav'
                path.write_bytes(b'fixture')
                paths[kind] = (str(folder), str(path))
            r['interactive'].update(folder=paths['usual'][0], backgrounds=paths['usual_bed'][0], slots=[
                franja(folders=[paths['morning'][0]]), franja('13:00', '14:00', folders=[paths['partial'][0]])])
            r['songs']['own_folder'] = paths['own'][0]
            migrated = p.migrate_content_editor(r)
            normalized = p.normalize_rule(migrated)
            self.assertEqual(migrated, normalized)
            self.assertEqual(p.migrate_content_editor(normalized), normalized)
            self.assertEqual(len(r['interactive']['slots']), 2)
            self.assertEqual(len(normalized['content_legacy_backup']['interactive']['slots']), 2)
            self.assertEqual(p.legacy_slots_for(normalized, 'interactive', normalized['schedules'][0]), [])
            self.assertEqual(len(p.legacy_slots_for(normalized, 'interactive', normalized['schedules'][1])), 1)
            voice = lambda rule, h: p.pick_rule_voice(rule, 'interactive', p.new_state(), 'v', 0, h*60)
            bed = lambda rule, h: p.pick_rule_background(rule, 'interactive', p.new_state(), 'b', 0, h*60)
            for h in range(24):
                self.assertEqual(voice(r, h), voice(normalized, h))
                self.assertEqual(bed(r, h), bed(normalized, h))
            sections = normalized['schedules'][0]['profile']['sections']
            sections['interactive']['backgrounds'] = [paths['bed'][0]]
            self.assertEqual(bed(normalized, 9), paths['bed'][1])
            self.assertEqual(voice(normalized, 9), paths['morning'][1])
            sections['interactive']['backgrounds'] = [str(Path(root)/'missing')]
            self.assertEqual(bed(normalized, 9), paths['usual_bed'][1])
            sections['interactive']['no_background'] = True
            self.assertIsNone(bed(normalized, 9))
            sections['songs'] = {'folders': [paths['speaker'][0]], 'backgrounds': [paths['bed'][0]]}
            self.assertEqual(p.find_song_locution(normalized, '/music/track.mp3', 0, 9*60), paths['own'][1])
            self.assertEqual(p.pick_rule_background(normalized, 'songs', p.new_state(), 'b', 0, 9*60), paths['bed'][1])

    def test_overlap_is_preserved(self):
        r = p.new_rule('Leda')
        r['schedules'] = [franja(), franja('11:00','15:00')]
        r['pause_return']['slots'] = [franja(folders=['original'])]
        new = p.migrate_content_editor(r)
        self.assertEqual(new['pause_return']['slots'], r['pause_return']['slots'])
        self.assertIn('original', p.legacy_slots_for(new,'pause_return',new['schedules'][1])[0]['folders'])

    def test_adjacent_and_midnight_shift_boundaries(self):
        r = p.new_rule('Leda')
        r['pause_call']['minute'] = 55
        r['schedules'] = [franja('22:00', '00:30'), dict(days=[1], start='00:30', end='02:00')]
        state = p.new_state()
        def events(day,h,m): return [kind for _,kind in p.clock_events([r],dt.datetime(2026,12,7+day,h,m),state)]
        self.assertEqual(events(0,21,59), [])
        self.assertEqual(events(0,22,0), ['shift_intro'])
        self.assertEqual(events(1,0,0), ['pause_return'])
        self.assertEqual(events(1,0,30), ['shift_intro'])
        self.assertEqual(events(1,0,30), [])
        self.assertEqual(events(1,1,0), ['pause_return'])

    def test_manager_keyboard_and_accessibility(self):
        app = QApplication.instance() or QApplication([])
        r = p.new_rule('Leda')
        r['schedules'] = [franja(profile={'sections': {'interactive': {'folders': ['C:/locuciones'], 'backgrounds': ['C:/fondos']}}})]
        dlg = PresenterRuleDialog(None, r)
        dlg.show()
        app.processEvents()
        self.assertEqual(dlg.tabs.tabText(0), 'Horarios')
        dlg.tabs.setCurrentIndex(1)
        link = next(b for b in dlg.tabs.currentWidget().findChildren(QPushButton) if b.text() == 'Ir a Horarios y contenido')
        QTest.keyClick(link, Qt.Key_Space)
        self.assertEqual(dlg.tabs.currentWidget(), dlg.schedule_page)
        self.assertTrue(dlg.schedule_list.hasFocus())
        preview = os.environ.get('SRB_PRESENTER_PREVIEW')
        if preview:
            dlg.grab().save(str(Path(preview) / 'presentador-horarios.png'))
        contents = _SlotProfileDialog(dlg, dlg.rule, dlg.schedules[0])
        contents.show()
        app.processEvents()
        bar = contents.tabs.tabBar()
        self.assertTrue(bar.hasFocus())
        QTest.keyClick(bar, Qt.Key_Right)
        self.assertEqual(contents.tabs.tabText(contents.tabs.currentIndex()), 'Mensajes interactivos')
        panels = contents._pages['interactive']
        for field, label in [('folders','Locuciones'),('backgrounds','Fondos musicales')]:
            listing = panels[field].folder_list
            interface = QAccessible.queryAccessibleInterface(listing)
            self.assertEqual(interface.role(), QAccessible.Role.List)
            self.assertEqual(interface.text(QAccessible.Text.Name), label+' de Mensajes interactivos')
            self.assertEqual(listing.count(), 1)
        check = panels['no_background']
        interface = QAccessible.queryAccessibleInterface(check)
        self.assertEqual(interface.role(), QAccessible.Role.CheckBox)
        self.assertEqual(interface.text(QAccessible.Text.Name), 'Sin fondo para Mensajes interactivos')
        if preview:
            contents.grab().save(str(Path(preview) / 'presentador-contenido.png'))
        QTest.keyClick(check, Qt.Key_Space)
        self.assertTrue(check.isChecked())
        self.assertFalse(panels['backgrounds'].isEnabled())
        self.assertEqual(contents.value()['sections']['interactive']['backgrounds'], ['C:/fondos'])
        contents.close()
        dlg.close()
