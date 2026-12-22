"""Windows audio gate: run each Qt/PCM scenario in a disposable process."""
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(sys.platform == 'win32', 'Requires the Windows audio build')
class InformativoWindows(unittest.TestCase):
    def test_cold_anchor_171_ab_diagnostic(self):
        import ast, json, os, re
        failures=[]
        from pathlib import Path
        folder=Path(__file__).resolve().parents[1]
        fixture=folder/'packaging'/'diagnostics'/'official-171-cold-ab.py'
        witness=fixture.with_name('pcm_cold_spectral_witness.py')
        proof=subprocess.run([sys.executable,'-u',str(witness)],cwd=folder,capture_output=True,text=True,errors='replace',timeout=12)
        self.assertEqual(proof.returncode,0,proof.stdout+proof.stderr)
        self.assertIn('PASS EARLY-NEWS-RESIDUE',proof.stdout)
        print(proof.stdout,flush=True)
        case=['--hour-format','12','--directo','--retardado','--boletin-frio','--tocks']
        results={'stock':[],'tail':[]}
        for order in (('stock','tail'),('tail','stock'),('stock','tail'),('tail','stock')):
            for mode in order:
                env=dict(os.environ,SRB_171_LAB_ANCHOR=mode)
                run=subprocess.run([sys.executable,'-u',str(fixture),*case],cwd=folder,env=env,
                                   capture_output=True,text=True,errors='replace',timeout=28)
                print('MODE-171',mode,run.returncode,run.stdout,run.stderr,flush=True)
                hit=re.search(r'MEASURED-PCM (\{[^\n]+\})',run.stdout)
                gap=ast.literal_eval(hit.group(1))['gap_samples'] if hit else None
                results[mode].append(gap)
                if not hit or (mode=='tail' and (run.returncode!=0 or gap!=0 or not re.search(r'wait-exit 0\.0',run.stdout))):
                    failures.append((mode,run.returncode,gap))
        print('LAB171-RESULTS',json.dumps(results),flush=True)
        self.assertFalse(failures,failures)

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
