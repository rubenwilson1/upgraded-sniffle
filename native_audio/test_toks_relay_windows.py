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

    def test_minuto_recuperado(self):
        self.assert_audio('recuperado')

    def test_media_hora_receptor_remoto(self):
        self.assert_audio('recuperado', '--remote', '--half')

    def test_medianoche(self):
        self.assert_audio('medianoche')

    def test_excluido(self):
        self.assert_audio('excluido')

    def test_conflicto_prefiere_exclusion(self):
        self.assert_audio('conflicto')

    def test_normal_con_fundido(self):
        # A normal signal ends a scheduled relay. Exercise a real local HTTP
        # stream so stopping the relay also stops its PCM, unlike the legacy
        # overlay fixture's permanent synthetic feed into the mixer.
        root = Path(__file__).resolve().parents[1]
        harness = root / 'packaging' / 'diagnostics' / 'pitidos-retransmision-pcm.py'
        proof = subprocess.run([sys.executable, '-u', '-X', 'faulthandler', str(harness),
                                'pips-only', '--fade-stop'], cwd=root,
                               env=dict(os.environ, QT_QPA_PLATFORM='offscreen', SRB_EXPECT_FULL_PIPS='1'),
                               capture_output=True, text=True, timeout=50)
        self.assertEqual(proof.returncode, 0, proof.stdout + '\n' + proof.stderr)
        for output in ('Master 1', 'encoder'):
            self.assertIn('Fundido previo activo ' + output, proof.stdout)
        print(proof.stdout.strip(), flush=True)
