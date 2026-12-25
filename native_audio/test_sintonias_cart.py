"""Cartuchera de sintonías: atajos, páginas ilimitadas y reproducción de la página activa."""
import os
import subprocess
import sys
import unittest
from pathlib import Path

SRC = (Path(__file__).resolve().parents[1] / 'main_app.py').read_text(encoding='utf-8')


class SintoniasCartSource(unittest.TestCase):
    def test_ctrl_number_plays_the_sintonia_and_no_longer_changes_pisador_page(self):
        self.assertIn('for prefix, callback in (("Ctrl+", self._play_sintonia), ("", self._play_pisador)):', SRC)
        self.assertNotIn('self._select_pisador_page), ("", self._play_pisador)', SRC)

    def test_duration_announce_moves_to_shift_j_and_ctrl_j_opens_the_manager(self):
        self.assertIn('("Shift+J", self._announce_playlist_duration)', SRC)
        self.assertNotIn('("Ctrl+J", self._announce_playlist_duration)', SRC)
        self.assertIn('QAction("Gestor de sintonías...", self, shortcut=QKeySequence("Ctrl+J")', SRC)
        self.assertIn('Mayús+J anuncia la duración de las pistas marcadas con Espacio.', SRC)

    def test_manager_keeps_pisadores_shortcut_and_loads_pages_manually(self):
        self.assertIn('QAction("Gestor de pisadores...", self, shortcut=QKeySequence("Ctrl+K")', SRC)
        for label in ('"Cargar página"', '"Añadir página"', '"Quitar página"'):
            self.assertIn(label, SRC)

    def test_both_carts_accept_more_than_ten_pages(self):
        self.assertNotIn('saved.get("pages", [])[:10]', SRC)
        self.assertIn('if i >= len(self._pisador_pages):', SRC)
        self.assertIn('if i >= len(self._sintonia_pages):', SRC)
        self.assertIn('sintonias_cartuchera.json', SRC)

    def test_the_active_page_plays_the_assigned_sintonia(self):
        self.assertIn('def _play_sintonia(self, index):', SRC)
        self.assertIn('def _play_sintonia_slot(self, slot):', SRC)
        self.assertIn('self._play_sintonias(manual=True, path=path)', SRC)
        self.assertIn('def _play_sintonias(self, checked=False, queued_path=None, auto_advance=False, *, manual=False, handoff_pcm_at=None, path=None):', SRC)


@unittest.skipUnless(sys.platform == 'win32' and os.environ.get('GITHUB_ACTIONS') == 'true',
                     'Disposable Windows CI only')
class SintoniasCartQtWindows(unittest.TestCase):
    def test_both_cart_managers_and_shortcuts(self):
        root = Path(__file__).resolve().parents[1]
        proof = subprocess.run([sys.executable, '-X', 'faulthandler', '-u',
                                str(root / 'packaging' / 'diagnostics' / 'cartucheras-sintonias-ui.py')],
                               cwd=root, env=dict(os.environ, QT_QPA_PLATFORM='offscreen', PYTHONUTF8='1'),
                               capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=30)
        print(proof.stdout + proof.stderr, flush=True)
        self.assertEqual(proof.returncode, 0, proof.stdout + proof.stderr)
        self.assertIn('PASS cartucheras Qt', proof.stdout)


if __name__ == '__main__':
    unittest.main()
