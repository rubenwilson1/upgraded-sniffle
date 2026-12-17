"""The Publicidad preview dialog opens, lists its sections and edits only its own draft."""
import os
import sys
import unittest
from unittest.mock import patch

if sys.platform != "win32":
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QTabWidget

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import publicidad_ui


class PublicidadPreview(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_sections_and_accessible_names(self):
        dialog = publicidad_ui.PublicidadPanel(None, {'spots': [], 'times': [], 'block': {'actions': []}}, lambda: None)
        tabs = dialog.findChildren(QTabWidget)[0]
        self.assertEqual([tabs.tabText(i) for i in range(tabs.count())],
                         ["Cuñas", "Horarios de publicidad", "Acciones", "Apertura", "Vista previa"])
        self.assertEqual(dialog.draft["spots"], [])
        self.assertEqual(dialog.draft["block"]["actions"], [])

    def test_rellenos_is_its_own_view_synced_with_horarios(self):
        draft = {"spots": [], "block": {"actions": []},
                 "times": [{"name": "Bloque 10", "days": "1,2", "time": "10:00:00"}],
                 "fillers": [{"name": "Mañana", "folders": ["C:/m"], "blocks": ["Bloque 10"], "windows": [{"days": [0], "start": "08:00:00", "end": "12:00:00"}]}]}
        dialog = publicidad_ui.PublicidadPanel(None, draft, lambda: None, "rellenos")
        tabs = dialog.findChildren(QTabWidget)[0]
        self.assertEqual([tabs.tabText(i) for i in range(tabs.count())], ["Rellenos", "Sincronización con horarios", "Relleno general"])
        lines = [dialog.sync.item(i).text() for i in range(dialog.sync.count())]
        self.assertEqual(len(lines), 2)
        self.assertIn("lunes 10:00:00: relleno Mañana", lines[0])
        self.assertIn("martes 10:00:00: sin relleno activo", lines[1])

    def test_general_filler_field_updates_draft_and_sync(self):
        draft = {"spots": [], "block": {"actions": []}, "fillers": [],
                 "times": [{"name": "Bloque 10", "days": "1", "time": "10:00:00"}]}
        dialog = publicidad_ui.PublicidadPanel(None, draft, lambda: None, "rellenos")
        self.assertEqual(dialog.sync.item(0).text(), "Bloque 10, lunes 10:00:00: sin relleno activo")
        dialog.general_field.setText("C:/Musica/general")
        self.assertEqual(dialog.draft["general"], ["C:/Musica/general"])
        self.assertIn("relleno general (C:/Musica/general)", dialog.sync.item(0).text())
        old = publicidad_ui.PublicidadPanel(None, {"spots": [], "times": [], "block": {"actions": []}, "general": ["a", "b"]}, lambda: None, "rellenos")
        self.assertEqual(old.draft["general"], ["a"])
        self.assertEqual(draft["general"], ["C:/Musica/general"])

    def test_live_config_saves_hot_on_every_change(self):
        saved = []
        original = {"spots": [], "times": [], "block": {"actions": []}}
        dialog = publicidad_ui.PublicidadPanel(None, original, lambda: saved.append(1))
        dialog.jingles["opening"].setText("x.mp3")
        self.assertEqual(original["block"]["opening"], "x.mp3")
        self.assertTrue(saved)
        self.assertTrue(dialog.enabled_box.isChecked())

    def test_schedule_dialog_edits_legacy_and_saves_combinations_with_legacy_fields(self):
        config = {'spots': [], 'block': {'actions': []}, 'times': [
            dict(name='Tarde', days='1,3', time='17:25:07', immediate=False,
                 wait_minutes=2, wait_seconds=4)]}
        saved = []
        panel = publicidad_ui.PublicidadPanel(None, config, lambda: saved.append(1))
        self.assertEqual(config['times'][0]['time'], '17:25:07')

        def submit(dialog):
            fields = dialog.fields
            self.assertEqual(fields['hours'].text(), '17')
            self.assertEqual(fields['minutes'].text(), '25')
            self.assertEqual(fields['seconds'].text(), '7')
            self.assertEqual(fields['weekdays'].days(), [1, 3])
            self.assertEqual([c.accessibleName() for c in fields['weekdays'].checks],
                             ['Lunes', 'Martes', 'Miércoles', 'Jueves', 'Viernes', 'Sábado', 'Domingo'])
            fields['weekdays'].checks[4].click()
            fields['hours'].setText('17, 18, 17')
            fields['minutes'].setText('25,55')
            fields['seconds'].setText('7, 31')
            dialog._validate()
            return dialog.result()

        with patch.object(publicidad_ui.Table, 'exec', submit):
            panel.modify('times', 'edit')
        rows = config['times']
        self.assertEqual([row['time'] for row in rows],
                         ['17:25:07', '17:25:31', '17:55:07', '17:55:31',
                          '18:25:07', '18:25:31', '18:55:07', '18:55:31'])
        self.assertTrue(all((row['days'], row['name'], row['wait_minutes'], row['wait_seconds'])
                            == ('1,3,5', 'Tarde', 2, 4) for row in rows))
        self.assertEqual(panel.pages['times'].count(), 1)
        self.assertIn('8 pases por día', panel.pages['times'].item(0).text())
        self.assertEqual(saved, [1])
        panel.modify('times', 'remove')
        self.assertEqual(config['times'], [])
        self.assertEqual(saved, [1, 1])

    def test_schedule_lists_reject_bad_values_and_empty_days(self):
        values = dict(name='Tarde', weekdays=[1], hours='1', minutes='25', seconds='0',
                      immediate=False, wait_minutes=0, wait_seconds=0)
        for changes in (dict(hours='24'), dict(minutes='60'), dict(seconds='60'),
                        dict(seconds='-1'), dict(hours='1,,2'), dict(weekdays=[])):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                publicidad_ui._schedule_rows(dict(values, **changes), 'test')

    def test_legacy_single_rows_do_not_merge(self):
        rows = [dict(name='Mismo', days='2', time=f'08:25:{second:02d}') for second in (5, 15)]
        self.assertEqual(publicidad_ui._schedule_groups(rows), [[0], [1]])

    def test_panels_live_inside_locuciones_and_build_block_does_not_touch_playlist(self):
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "main_app.py"), encoding="utf-8") as stream:
            source = stream.read()
        self.assertNotIn("vista de prueba", source)
        self.assertIn('publicidad_tabs.addTab(self.rellenos_panel, "Rellenos")', source)
        self.assertIn('locuciones_tabs.addTab(publicidad_tabs, "Publicidad")', source)
        body = source.split("def _publicidad_build_block", 1)[1].split("def _execute_publicidad_event", 1)[0]
        for forbidden in ("list_tracks", "_priority_queue", "scheduler"):
            self.assertNotIn(forbidden, body)


if __name__ == "__main__":
    unittest.main()
