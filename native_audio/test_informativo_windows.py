"""Windows audio gate: run each Qt/PCM scenario in a disposable process."""
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(sys.platform == 'win32', 'Requires the Windows audio build')
class InformativoWindows(unittest.TestCase):
    def test_private_official_cold_handoff_exact_product(self):
        folder=ROOT/'packaging'/'diagnostics'
        witness=subprocess.run([sys.executable,'-u',str(folder/'pcm_cold_spectral_witness.py')],
                               cwd=ROOT,capture_output=True,text=True,errors='replace',timeout=15)
        self.assertEqual(witness.returncode,0,witness.stdout+witness.stderr)
        self.assertIn('PASS EARLY-NEWS-RESIDUE',witness.stdout)
        print(witness.stdout,flush=True)
        args=['--hour-format','12','--directo','--retardado','--boletin-frio','--tocks']
        for trial in range(4):
            with self.subTest(trial=trial):
                case=subprocess.run([sys.executable,'-u',str(folder/'informativo-hourly-pcm.py'),*args],
                                    cwd=ROOT,capture_output=True,text=True,errors='replace',timeout=35)
                print('PRIVATE171-COLD-EXACT',trial,case.returncode,case.stdout,case.stderr,flush=True)
                self.assertEqual(case.returncode,0,case.stdout+case.stderr)
                self.assertRegex(case.stdout,r'PASS tocks y voz antes del boletín.*gap_samples.: 0')

    def test_manager_and_protected_hourly_audio(self):
        cases = (
            ('informativo-ui.py',),
            ('exclusiones-fechas-ui.py',),
            ('informativo-hourly-pcm.py', '--directo', '--posiciones'),
            ('informativo-hourly-pcm.py', '--retardado', '--hour-format', '12'),
            ('informativo-hourly-pcm.py', '--missing-hour'),
            ('locucion-mp3-frontera.py', '--hour-format', '12', '--directo', '--bad-mp3'),
            ('locucion-mp3-frontera.py', '--hour-format', '12', '--directo', '--bad-mp3', '--retardado'),
            ('locucion-mp3-frontera.py', '--hour-format', '12', '--directo', '--valid-mp3'),
            ('locucion-mp3-frontera.py', '--hour-format', '12', '--directo', '--valid-mp3', '--retardado'),
            ('informativo-hourly-pcm.py', '--hour-format', '12', '--directo', '--retardado', '--boletin-frio'),
            ('informativo-hourly-pcm.py', '--hour-format', '12', '--directo', '--retardado', '--boletin-frio', '--tocks'),
            ('informativo-hourly-pcm.py', '--hour-format', '12', '--directo', '--retardado', '--boletin-renovado'),
            ('informativo-hourly-pcm.py', '--hour-format', '12', '--directo', '--retardado', '--boletin-renovado-largo'),
            ('informativo-hourly-pcm.py', '--directo', '--excluir-hora-anual'),
            ('informativo-hourly-pcm.py', '--directo', '--excluir-informativo-anual'),
            ('informativo-hourly-pcm.py', '--directo', '--posiciones', '--promos'),
        )
        for case in cases:
            with self.subTest(case=case):
                script, *arguments = case
                result = subprocess.run([sys.executable, '-u', str(ROOT/'packaging'/'diagnostics'/script), *arguments],
                                        cwd=ROOT, capture_output=True, text=True, errors='replace', timeout=45)
                self.assertEqual(result.returncode, 0, result.stdout + '\n' + result.stderr)
                self.assertIn('PASS ', result.stdout)
                print(result.stdout.strip(), flush=True)
