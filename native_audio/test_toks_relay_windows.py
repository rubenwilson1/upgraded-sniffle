"""Exercise timed tones and relay PCM with no connected equipment or studio profile."""
import os
from pathlib import Path
import subprocess
import sys
import unittest


@unittest.skipUnless(sys.platform == 'win32' and os.environ.get('GITHUB_ACTIONS') == 'true'
                     and os.environ.get('RUNNER_ENVIRONMENT') == 'github-hosted',
                     'Disposable Windows CI only')
class ToksRelayPcm(unittest.TestCase):
    def assert_audio(self, *args):
        root = Path(__file__).resolve().parents[1]
        harness = root / 'packaging' / 'diagnostics' / 'toks-retransmision-pcm.py'
        proof = subprocess.run([sys.executable, '-u', '-X', 'faulthandler', str(harness), *args],
                               cwd=root, env=dict(os.environ, QT_QPA_PLATFORM='offscreen'),
                               capture_output=True, text=True, timeout=50)
        self.assertEqual(proof.returncode, 0, proof.stdout + '\n' + proof.stderr)
        self.assertIn('TOKS/PCM', proof.stdout)
        print(proof.stdout.strip(), flush=True)

    def test_pointual(self):
        self.assert_audio('en-punto')

    def test_omite_segundo_perdido(self):
        self.assert_audio('omitido')

    def test_omite_minuto_perdido(self):
        self.assert_audio('minuto')

    def test_media_hora_receptor_remoto_puntual(self):
        self.assert_audio('en-punto', '--remote', '--half')

    def test_media_hora_receptor_remoto_omitida(self):
        self.assert_audio('omitido', '--remote', '--half')

    def test_omite_fecha_anterior_al_cruzar_medianoche(self):
        self.assert_audio('medianoche')

    def test_excluido(self):
        self.assert_audio('excluido')

    def test_conflicto_prefiere_exclusion(self):
        self.assert_audio('conflicto')

    def test_normal_con_fundido(self):
        self.assert_audio('normal')

    def test_normal_no_deja_fundido_pegado_si_se_omite(self):
        self.assert_audio('normal-omitido')

    def test_omite_si_el_tick_cruza_su_limite(self):
        self.assert_audio('vence-en-tick')

    def test_el_planificador_conserva_recuperacion(self):
        self.assert_audio('planificador')

    def test_puntual_antes_de_medianoche(self):
        self.assert_audio('en-punto', '--midnight')

    def test_un_retroceso_no_recupera_la_senal(self):
        self.assert_audio('retroceso')
