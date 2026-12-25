"""Real Windows build checks for the legacy Python playback and settings paths."""
import os
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(sys.platform == 'win32' or (ROOT/'libsrb_audio.so').is_file(), 'native audio library required')
class PendingLegacyRegression(unittest.TestCase):
    def run_lab(self, fixture, marker, *args):
        command = [sys.executable,'-u',str(ROOT/'packaging'/'diagnostics'/fixture),*args]
        env = dict(os.environ,QT_QPA_PLATFORM='offscreen',PYTHONUTF8='1')
        run = subprocess.run(command,cwd=ROOT,env=env,capture_output=True,encoding='utf-8',timeout=70)
        print(run.stdout,flush=True)
        self.assertEqual(run.returncode,0,run.stdout+run.stderr)
        self.assertIn(marker,run.stdout)
        return run.stdout

    def test_music_trim_encoder_pcm(self):
        self.run_lab('latency-playlist-pcm.py','PASS recorte en PCM de Lista Principal','principal',
                     '--folder-type','Indicativo','--folder-subdir','--out','0','--overlap','0',
                     '--duration','3','--silence-db','-20','--test-trim-edges')

    def test_settings_remove_qt_tree_after_both_modal_results(self):
        result = self.run_lab('settings-dialog-lifetime.py','PASS Configuración: 8 diálogos y temporizadores liberados')
        self.assertIn('PASS Planificador: una ventana reutilizada, editores liberados',result)
