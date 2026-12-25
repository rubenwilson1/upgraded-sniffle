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
        for scenario in ('bloque', 'desactivada', 'duracion-sin-tono', 'duracion-primera-cuna', 'fundidos-archivo', 'jingles-tonos-prioridad', 'fundidos-jingle-cuna', 'fundidos-cuna-jingle', 'fundidos-carpetas-rotacion', 'inmediato-vencido'):
            with self.subTest(scenario=scenario):
                result = subprocess.run(
                    [sys.executable, str(root / 'packaging' / 'diagnostics' / 'publicidad-bloque.py'), scenario],
                    capture_output=True, text=True, timeout=90)
                print(result.stdout)
                print(result.stderr, file=sys.stderr)
                self.assertEqual(result.returncode, 0, result.stdout[-2000:] + result.stderr[-2000:])

    def test_receptor_inmediato_y_senal_horaria(self):
        root = Path(__file__).resolve().parents[1]
        script = root / 'packaging' / 'diagnostics' / 'publicidad-receptor-pcm.py'
        scenarios = [
            ('receptor-por-tono-25',), ('pips-mismo-segundo',), ('pips-y-dos-pases',),
            ('pips-superpuestos',), ('pips-referencia',), ('otro-receptor-y-pase',), ('tarde',), ('bloque-secuencia-25',),
            ('planificador-previo', '--delete-before-25', '--follow-55'),
            ('monitor-manual-25', '--capture-master', '--single-copy-check'),
            ('monitor-manual-25', '--programme-monitor-muted', '--raw-encoder', '--single-copy-check'),
            ('monitor-manual-25', '--python-mixer', '--single-copy-check'),
        ]
        for args in scenarios:
            with self.subTest(scenario=' '.join(args)):
                env = dict(os.environ, QT_QPA_PLATFORM='offscreen')
                result = subprocess.run([sys.executable, str(script), *args], env=env,
                                        capture_output=True, text=True, timeout=45)
                print(result.stdout)
                print(result.stderr, file=sys.stderr)
                self.assertEqual(result.returncode, 0, result.stdout[-2000:] + result.stderr[-2000:])


if __name__ == '__main__':
    unittest.main()
