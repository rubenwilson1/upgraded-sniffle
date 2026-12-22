"""Real Windows CI: la pestaña Publicidad dispara su bloque funcional en la mezcla."""
import os
from pathlib import Path
import subprocess
import sys
import unittest


@unittest.skipUnless(sys.platform == 'win32' and os.environ.get('GITHUB_ACTIONS') == 'true'
                     and os.environ.get('RUNNER_ENVIRONMENT') == 'github-hosted',
                     'Disposable Windows CI only')
class PublicidadWindows(unittest.TestCase):
    def test_bloque_funcional_en_windows(self):
        root = Path(__file__).resolve().parents[1]
        for scenario in ('bloque', 'desactivada', 'duracion-sin-tono', 'duracion-primera-cuna', 'fundidos-archivo', 'jingles-tonos-prioridad', 'fundidos-jingle-cuna', 'fundidos-cuna-jingle', 'fundidos-carpetas-rotacion', 'fundidos-encadenados', 'fundidos-encadenados-tarde', 'inmediato-vencido'):
            with self.subTest(scenario=scenario):
                result = subprocess.run(
                    [sys.executable, str(root / 'packaging' / 'diagnostics' / 'publicidad-bloque.py'), scenario],
                    capture_output=True, text=True, timeout=90)
                print(result.stdout)
                print(result.stderr, file=sys.stderr)
                self.assertEqual(result.returncode, 0, result.stdout[-2000:] + result.stderr[-2000:])


if __name__ == '__main__':
    unittest.main()
