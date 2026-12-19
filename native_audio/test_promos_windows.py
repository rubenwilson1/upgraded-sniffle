"""Run the Promo manager and PCM proof with the Windows native mixer."""
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(sys.platform == 'win32', 'Requires the Windows audio build')
class PromosWindows(unittest.TestCase):
    def test_manager_and_pcm(self):
        for case in ('gestor', 'inmediato', 'retardado', 'excluido', 'caducado', 'hora', 'carpeta', 'rotacion', 'anual-vigente', 'anual-fuera'):
            with self.subTest(case=case):
                result = subprocess.run([sys.executable, '-u', str(ROOT/'packaging'/'diagnostics'/'promos-lab.py'), case],
                                        cwd=ROOT, capture_output=True, text=True, errors='replace', timeout=45)
                self.assertEqual(result.returncode, 0, result.stdout+'\n'+result.stderr)
                self.assertIn('PASS Promos '+case, result.stdout)
                print(result.stdout.strip(), flush=True)

    def test_planner_m3u_resumes_after_the_entire_promo_tanda(self):
        for case in ('wait-hidden','wait-visible','wait-expired','wait-twice','now-hidden','now-visible','now-fade','now-midnight'):
            with self.subTest(case=case):
                result = subprocess.run([sys.executable,'-u',str(ROOT/'packaging'/'diagnostics'/'promos-planner-m3u.py'),case],
                                        cwd=ROOT,capture_output=True,text=True,errors='replace',timeout=45)
                self.assertEqual(result.returncode,0,result.stdout+'\n'+result.stderr)
                self.assertIn('PASS promos en M3U '+case,result.stdout)
                print(result.stdout.strip(),flush=True)
