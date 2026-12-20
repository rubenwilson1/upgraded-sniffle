"""Compare unchanged and candidate application code on one isolated Windows runner."""
import os
from pathlib import Path
import subprocess
import sys
import unittest


@unittest.skipUnless(sys.platform == 'win32' and os.environ.get('RUNNER_ENVIRONMENT') == 'github-hosted',
                     'Disposable Windows CI only')
class SameRunnerComparison(unittest.TestCase):
    def test_compare_application(self):
        root = Path(__file__).resolve().parents[1]
        src = root / 'main_app.py'
        candidate = src.read_bytes()
        reference = subprocess.check_output(['git', 'show', 'd4edd8c50fe5f9383a4b0c70b1eee10dc5779e59:main_app.py'], cwd=root)
        self.assertNotEqual(candidate, reference)
        options = ('--hour-format', '12', '--directo', '--retardado')
        cases = {
            'boletin-renovado': ('informativo-hourly-pcm.py', *options, '--boletin-renovado-largo'),
            'boletin-frio': ('informativo-hourly-pcm.py', *options, '--boletin-frio'),
            'boletin-posiciones': ('informativo-hourly-pcm.py', '--directo', '--posiciones'),
            'mp3-valid-retardado': ('locucion-mp3-frontera.py', *options, '--valid-mp3'),
            'promos-carpeta': ('promos-lab.py', 'carpeta'),
        }
        role = {'589-reference': reference, '590-candidate': candidate}
        try:
            for iteration in range(3):
                for case, (name, *args) in cases.items():
                    for label in list(role)[::1 if iteration % 2 == 0 else -1]:
                        src.write_bytes(role[label])
                        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', PYTHONDONTWRITEBYTECODE='1',
                                   PYTHONPYCACHEPREFIX=str(root / ('.cache-ab-' + label)))
                        p = subprocess.run([sys.executable, '-u', str(root/'packaging'/'diagnostics'/name), *args],
                                           cwd=root, env=env, capture_output=True, text=True, errors='replace', timeout=50)
                        print(f'AB-RESULT {case} repetition={iteration+1} app={label} exit={p.returncode}', flush=True)
                        for line in (p.stdout + '\n' + p.stderr).splitlines():
                            if line.strip():
                                print(f'AB-OUTPUT {case} {label} {line}', flush=True)
                        self.assertIn(p.returncode, (0, 1))
        finally:
            src.write_bytes(candidate)
