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
    def test_advertising_checkbox_has_accessible_label_and_keeps_saved_value(self):
        app = QApplication.instance() or QApplication([])
        rule = p.new_rule('Leda')
        slot = franja(profile={'controls': {'songs': {'exclude_music_events': False}}})
        dialog = _SlotProfileDialog(None, rule, slot)
        field = dialog._controls['songs']['exclude_music_events']
        label = 'No actuar durante los bloques de publicidad'
        self.assertEqual(field.text(), label)
        self.assertEqual(QAccessible.queryAccessibleInterface(field).text(QAccessible.Text.Name), label)
        self.assertFalse(field.isChecked())
        field.setChecked(True)
        slot['profile'] = dialog.value()
        self.assertTrue(p.exclude_advertising(rule, slot))
        dialog.close()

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

    def test_per_shift_upgrade_preserves_full_lookup_and_can_edit_one_shift(self):
        import copy
        import json
        with tempfile.TemporaryDirectory() as root:
            def folder(name, *files):
                d = Path(root, name)
                d.mkdir()
                for f in files:
                    (d / f).write_bytes(b'fixture')
                return str(d)
            own = folder('own', 'A.wav')
            speaker = folder('speaker', 'A.wav', 'B.wav')
            local = folder('local', 'A.wav', 'C.wav')
            bed = folder('bed', 'base.wav')
            usual = folder('usual', 'greeting.wav')
            special = folder('special', 'special.wav')
            r = p.new_rule('Leda')
            r['schedules'] = [franja(), franja('11:00','16:00', profile={
                'music_folders': ['music'], 'music_shuffle': False,
                'sections': {'songs': {'folders': [local], 'no_background': True}}}),
                franja('22:00', '02:00')]
            r['content_defaults'] = {'sections': {'songs': {'folders': [speaker],
                'own_folders': [own], 'backgrounds': [bed]}}}
            r['shift_intro'].update(folder=usual, slots=[franja('13:00','14:00', folders=[special])])
            r['pause_return'].update(folder=usual, backgrounds=bed)
            original = copy.deepcopy(r)
            migrated = p.migrate_content_per_shift(r)
            self.assertEqual(original, r)
            migrated = p.normalize_rule(json.loads(json.dumps(migrated)))
            self.assertEqual(p.migrate_content_per_shift(migrated), migrated)
            lookup = lambda rule, day, minute: tuple(p.find_song_locution(rule, '/songs/'+f, day, minute)
                for f in ('A.mp3', 'B.mp3', 'C.mp3')) + tuple(p.pick_rule_voice(rule, k, p.new_state(), 'v', day, minute)
                for k in p.MESSAGE_SECTIONS) + tuple(p.pick_rule_background(rule, k, p.new_state(), 'b', day, minute)
                for k in ('songs', *p.MESSAGE_SECTIONS))
            for day, minute in [(0, 480), (0, 690), (0, 720), (0, 780), (0, 840), (0, 1320), (1, 0), (1, 90)]:
                self.assertEqual(lookup(original, day, minute), lookup(migrated, day, minute), (day, minute))
            self.assertEqual(lookup(migrated, 0, 780)[0:3], (os.path.join(own,'A.wav'), os.path.join(speaker,'B.wav'), os.path.join(local,'C.wav')))
            self.assertEqual(lookup(migrated, 0, 780)[4], os.path.join(special,'special.wav'))
            self.assertIsNone(lookup(migrated, 0, 780)[8])
            migrated['schedules'][0]['profile']['compat_fallback']['songs'].pop('own_folders')
            self.assertEqual(lookup(migrated, 0, 500)[0], os.path.join(speaker,'A.wav'))
            self.assertEqual(lookup(migrated, 0, 750)[0], os.path.join(own,'A.wav'))
            migrated['schedules'].append(franja('17:00','19:00'))
            self.assertTrue(all(x is None for x in lookup(migrated,0,18*60)))

    def test_editar_franja_no_ofrece_mutacion_de_lista(self):
        app = QApplication.instance() or QApplication([])
        rule = p.new_rule('Leda')
        item = franja(profile={'music_folders': ['anterior'], 'music_shuffle': False})
        dialog = _SlotProfileDialog(None, rule, item)
        self.addCleanup(dialog.close)
        tabs = [dialog.tabs.tabText(i) for i in range(dialog.tabs.count())]
        self.assertIn('Presentación de canciones', tabs)
        self.assertNotIn('Música', tabs)
        self.assertIn('Música de referencia', tabs)
        self.assertEqual(dialog._reference_music.folders, ['anterior'])
        self.assertEqual(dialog.value()['music_folders'], ['anterior'])
        self.assertFalse(dialog.value()['music_shuffle'])
        if os.environ.get('SRB_PRESENTER_CAPTURE'):
            dialog.tabs.setCurrentIndex(tabs.index('Música de referencia'))
            dialog.show(); app.processEvents()
            self.assertTrue(dialog.grab().save(os.environ['SRB_PRESENTER_CAPTURE']))

    def test_unedited_legacy_format_keeps_the_last_resort_after_defaults(self):
        with tempfile.TemporaryDirectory() as root:
            def folder(name, *files):
                d = Path(root, name)
                d.mkdir()
                for f in files:
                    (d / f).write_bytes(b'fixture')
                return str(d)
            before = folder('before', 'A.wav', 'B.wav')
            after = folder('after', 'A.wav')
            r = p.new_rule('Leda')
            r['schedules'] = [franja()]
            r["songs"].update(folder=before)
            r["shift_intro"].update(backgrounds=before)
            r['content_defaults'] = {'sections': {'songs': {'folders': [after]}}}
            migrated = p.migrate_content_per_shift(r)
            migrated['schedules'].append(franja('12:00', '16:00'))
            for f, expected in [('A', after), ('B', before)]:
                self.assertEqual(p.find_song_locution(migrated, f'/track/{f}.mp3', 0, 540), os.path.join(expected, f+'.wav'))
                self.assertIsNone(p.find_song_locution(migrated, f'/track/{f}.mp3', 0, 720))
            self.assertIsNotNone(p.pick_rule_background(migrated, 'shift_intro', p.new_state(), 'b', 0, 540))
            self.assertIsNone(p.pick_rule_background(migrated, 'shift_intro', p.new_state(), 'b', 0, 720))

    def test_single_voice_never_uses_second_library_or_overlapping_presenter(self):
        with tempfile.TemporaryDirectory() as root:
            first = Path(root, 'primary')
            second = Path(root, 'secondary')
            first.mkdir(); second.mkdir()
            (first / 'A.wav').write_bytes(b'primary')
            (second / 'A.wav').write_bytes(b'secondary')
            (second / 'B.wav').write_bytes(b'secondary')
            base = p.new_rule('Primero')
            base['schedules'] = [franja('22:00','02:00', profile={'sections': {'songs': {
                'own_folders': [str(first)], 'folders': [str(second)]}}})]
            alternate = p.new_rule('Segundo')
            alternate['schedules'] = [dict(days=[1], start='00:30', end='01:30', profile={
                'sections': {'songs': {'own_folders': [str(second)]}}})]
            for r in (base, p.migrate_content_per_shift(base)):
                for t in (0, 120):
                    self.assertIsNone(p.pick_song_presenter([r, alternate], 'B.mp3', 1, t, single_voice=True))
                self.assertEqual(p.pick_song_presenter([r, alternate], 'A.mp3', 1, 0, single_voice=True)[1], str(first / 'A.wav'))
                for name in ('A', 'B'):
                    self.assertIsNone(p.pick_song_presenter([r, alternate], name+'.mp3', 1, 30, single_voice=True))
                self.assertIsNone(p.pick_song_presenter([alternate, r], 'A.mp3', 1, 30, single_voice=True))
                state = p.new_state()
                p.clock_events([r, alternate], dt.datetime(2026,12,7,23,59), state, single_voice=True)
                self.assertEqual(p.clock_events([r, alternate], dt.datetime(2026,12,8,0,30), state, single_voice=True), [])
                self.assertEqual(p.clock_events([r, alternate], dt.datetime(2026,12,8,1,0), state, single_voice=True), [])
                events = p.clock_events([r, alternate], dt.datetime(2026,12,8,1,30), state, single_voice=True)
                self.assertEqual([(x['name'], k) for x,k in events], [('Primero','pause_return')])
            base['enabled'] = False
            self.assertEqual(p.pick_song_presenter([base, alternate], 'B.mp3', 1, 30, single_voice=True)[1], str(second / 'B.wav'))

    def test_remembered_shift_stays_through_overlap_and_restart(self):
        from itertools import permutations
        a, b, c = [p.new_rule(n) for n in ('Leda', 'Rubén', 'Tonet')]
        a['schedules'] = [franja('22:00','02:00')]
        b['schedules'] = [dict(days=[1], start='00:30', end='04:00')]
        c['schedules'] = [dict(days=[1], start='01:00', end='03:00')]
        def time(day,h,m=0): return dt.datetime(2026,12,7+day,h,m)
        with tempfile.TemporaryDirectory() as root:
            path = Path(root, 'presenter-owner.json')
            self.assertIsNone(p.read_presenter_owner(path))
            for rs in permutations([a,b,c]):
                start = p.presenter_shift_owner(rs, time(0,22))
                self.assertIs(start[0], a)
                p.save_presenter_owner(path, start[2])
                for now in (time(1,0,30), time(1,1), time(1,1,59)):
                    self.assertIsNone(p.presenter_shift_owner(rs, now))
                    self.assertIs(p.presenter_shift_owner(rs, now, p.read_presenter_owner(path))[0], a)
                state = p.new_state()
                p.clock_events(rs, time(1,0), state, single_voice=True, owner=start)
                now = time(1,0,30)
                owner = p.presenter_shift_owner(rs, now, p.read_presenter_owner(path))
                self.assertEqual([(r['name'], k) for r,k in p.clock_events(rs, now, state, single_voice=True, owner=owner)], [('Leda','pause_return')])
                self.assertIsNone(p.presenter_shift_owner(rs, time(1,2), start[2]))
                self.assertIs(p.presenter_shift_owner(rs, time(1,3), start[2])[0], b)
                self.assertNotEqual(p.presenter_shift_owner(rs, time(7,22), start[2])[2], start[2])
            b['schedules'][0]['start'] = '01:00'
            self.assertIsNone(p.presenter_shift_owner([b,c], time(1,1)))
            path.write_text('{broken', encoding='utf-8')
            self.assertIsNone(p.read_presenter_owner(path))
            a['schedules'].insert(0, franja('23:00','03:00'))
            picked = p.presenter_shift_owner([a], time(0,22))
            self.assertEqual(p.presenter_shift_owner([a,b], time(1,1), picked[2])[1]['start'], '22:00')

    def test_saving_removed_shift_invalidates_incumbent_before_next_intervention(self):
        a, b, c = [p.new_rule(n) for n in ('Leda', 'Rubén', 'Tonet')]
        a['schedules'] = [franja('08:00','12:00')]
        b['schedules'] = [franja('10:00','14:00')]
        c['schedules'] = [franja('10:30','15:00')]
        start = dt.datetime(2026,12,7,8)
        now = dt.datetime(2026,12,7,11)
        previous = p.presenter_shift_owner([a,b,c], start)[2]
        self.assertIs(p.presenter_shift_owner([c,b,a], now, previous)[0], a)
        state = p.new_state()
        p.clock_events([a,b], start, state, single_voice=True, owner=p.presenter_shift_owner([a,b],start))
        a['schedules'].clear()
        self.assertIsNone(p.presenter_shift_owner([c,b,a], now, previous))
        self.assertEqual(p.clock_events([c,b,a], now, state, single_voice=True), [])
        owner = p.presenter_shift_owner([b,a], now, previous)
        self.assertIs(owner[0], b)
        self.assertNotEqual(owner[2], previous)
        self.assertEqual([(r['name'], k) for r,k in p.clock_events([b,a], now, state,
                         single_voice=True, owner=owner)], [('Rubén','pause_return')])

    def test_pause_minute_can_override_this_shift_without_touching_existing_minutes(self):
        a = p.new_rule('Leda')
        a['pause_call']['minute'] = 30
        a['schedules'] = [franja('08:00','11:00'), franja('13:00','16:00', profile={'pause_call_minute': 0})]
        a = p.normalize_rule(a)
        self.assertEqual(a['pause_call']['minute'], 30)
        state = p.new_state()
        def events(h, m):
            now = dt.datetime(2026,12,7,h,m)
            return [kind for _,kind in p.clock_events([a],now,state)]
        self.assertEqual(events(8,28), ['pause_call'])
        self.assertEqual(events(8,58), [])
        self.assertEqual(events(13,28), [])
        self.assertEqual(events(13,58), ['pause_call'])
        self.assertEqual(events(15,58), ['farewell'])
        self.assertEqual(events(16,58), [])

    def test_every_outside_content_setting_is_retained_then_editable_by_shift(self):
        app = QApplication.instance() or QApplication([])
        rule = p.new_rule('Leda')
        rule['songs'].update(every=3, level=19, down_ms=810, up_ms=710, exclude_music_events=False)
        rule['interactive'].update(every=7, level=42, random=False)
        rule['shift_intro'].update(random=False, level=50)
        rule['pause_call'].update(minute=26, level=57)
        rule['pause_return']['level'] = 65
        rule['farewell']['level'] = 32
        rule['schedules'] = [franja(), franja('12:00','16:00')]
        outer = PresenterRuleDialog(None, rule)
        saved = outer.value()
        slot = _SlotProfileDialog(outer, outer.rule, outer.schedules[0])
        slot.show(); app.processEvents()
        values = slot.value()
        for kind, fields in p.SLOT_CONTROLS.items():
            self.assertEqual(values['controls'][kind], {field: rule[kind][field] for field in fields})
        self.assertEqual(values['pause_call_minute'], 26)
        preview = os.environ.get('SRB_PRESENTER_PREVIEW')
        if preview:
            slot.grab().save(str(Path(preview) / 'presentador-canciones-franja.png'))
        slot.tabs.setCurrentIndex(1); app.processEvents()
        interval = slot._controls['interactive']['every']
        self.assertEqual(QAccessible.queryAccessibleInterface(interval).text(QAccessible.Text.Name), 'Cada cuántas canciones')
        QTest.keyClick(interval, Qt.Key_Up)
        saved['schedules'][0]['profile'] = slot.value()
        saved = p.normalize_rule(saved)
        self.assertEqual(p.effective_section(saved, 'interactive', saved['schedules'][0])['every'], 8)
        self.assertEqual(p.effective_section(saved, 'interactive', saved['schedules'][1])['every'], 7)
        if preview:
            slot.grab().save(str(Path(preview) / 'presentador-mensajes-franja.png'))
        slot.close(); outer.close()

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
        self.assertFalse(any('habitual' in b.text().lower() for b in dlg.findChildren(QPushButton)))
        self.assertEqual(dlg.tabs.count(), 1)
        focus = dlg.schedule_list
        focus.setFocus()
        self.assertTrue(focus.hasFocus())
        preview = os.environ.get('SRB_PRESENTER_PREVIEW')
        if preview:
            dlg.grab().save(str(Path(preview) / 'presentador-horarios.png'))
        contents = _SlotProfileDialog(dlg, dlg.rule, dlg.schedules[0])
        contents.show()
        app.processEvents()
        bar = contents.tabs.tabBar()
        self.assertTrue(bar.hasFocus())
        self.assertEqual(set(contents._pages['songs']), {'own_folders', 'backgrounds', 'no_background'})
        if preview:
            contents.grab().save(str(Path(preview) / 'presentador-locuciones-una-voz.png'))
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
        contents.tabs.setCurrentIndex(3)
        minute = contents.pause_call_minutes
        minute.setFocus()
        self.assertEqual(QAccessible.queryAccessibleInterface(minute).text(QAccessible.Text.Name),
                         'Minutos de las pausas publicitarias, separados por comas')
        self.assertEqual(minute.text(), '0')
        minute.selectAll()
        QTest.keyClicks(minute, '25, 55')
        self.assertEqual(contents.value()['pause_call_minute'], 25)
        self.assertEqual(contents.value()['pause_call_minutes'], [25, 55])
        reopened = _SlotProfileDialog(None, p.new_rule("Leda"), franja(profile=contents.value()))
        self.assertEqual(reopened.pause_call_minutes.text(), '25, 55')
        reopened.close()
        if preview:
            contents.grab().save(str(Path(preview) / 'presentador-ida-a-pausa.png'))
        contents.tabs.setCurrentIndex(1)
        QTest.keyClick(check, Qt.Key_Space)
        self.assertTrue(check.isChecked())
        self.assertFalse(panels['backgrounds'].isEnabled())
        self.assertEqual(contents.value()['sections']['interactive']['backgrounds'], ['C:/fondos'])
        contents.close()
        with_backup = dict(dlg.schedules[0], profile={'sections': {}, 'compat_fallback': {
            'songs': {'own_folders': ['C:/libreria anterior'], 'folders': ['C:/segunda voz']}}})
        compat = _SlotProfileDialog(dlg, dlg.rule, with_backup)
        compat.show()
        app.processEvents()
        target = next(i for i in range(compat.tabs.count())
                      if compat.tabs.tabText(i) == 'Respaldo: Presentación de canciones')
        compat.tabs.setCurrentIndex(target)
        app.processEvents()
        self.assertEqual(compat.tabs.tabText(compat.tabs.currentIndex()), 'Respaldo: Presentación de canciones')
        fallback = compat._fallback['songs']['own_folders']
        self.assertEqual(QAccessible.queryAccessibleInterface(fallback.folder_list).text(QAccessible.Text.Name),
                         'Locuciones propias de respaldo de Presentación de canciones')
        self.assertEqual(compat.value()['compat_fallback']['songs']['own_folders'], ['C:/libreria anterior'])
        if preview:
            compat.grab().save(str(Path(preview) / 'presentador-respaldo.png'))
        fallback.folder_list.setCurrentRow(0)
        QTest.keyClick(fallback.folder_list, Qt.Key_Delete)
        self.assertEqual(compat.value()['compat_fallback']['songs'], {'folders': ['C:/segunda voz']})
        compat.close()
        dlg.close()
