"""Windows test job: real editor and correctly separated show/ads/news audio."""
from pathlib import Path
import subprocess
import sys
import unittest


@unittest.skipUnless(sys.platform=='win32','Windows native audio build')
class ProgramasEnlatadosWindows(unittest.TestCase):
    root=Path(__file__).resolve().parents[1]

    def run_fixture(self,name,marker,*args):
        fixture=self.root/'packaging'/'diagnostics'/name
        run=subprocess.run([sys.executable,'-u',str(fixture),*args],cwd=self.root,capture_output=True,
                           text=True,errors='replace',timeout=50)
        print(run.stdout,flush=True)
        self.assertEqual(run.returncode,0,run.stdout+run.stderr)
        self.assertIn(marker,run.stdout)
        return run.stdout

    def test_visible_order_with_keyboard_and_missing_file_keeps_position(self):
        output = self.run_fixture('enlatados-ui.py','PASS orden visible y persistente de lunes a viernes por teclado')
        self.assertIn('PASS Enlatados subcarpetas',output)
        self.assertIn('PASS Enlatados próximo pase: sin botones retirados',output)
        self.assertIn('PASS Enlatados casilla activa:',output)
        self.assertIn('PASS Enlatados refresco automatico:',output)
        self.assertIn('PASS Enlatados fuente unica:',output)
        self.assertIn('PASS Enlatados por fecha:',output)

    def test_replay_only_exact_elapsed_dated_file(self):
        self.run_fixture('enlatados-pcm.py','PASS PCM Enlatados pase vencido:', '--replay-date')

    def test_real_audio_each_pass_only_one_segment_with_ads_between(self):
        self.run_fixture('enlatados-pcm.py','PASS PCM enlatados: lunes 1, publicidad, informativo, lunes 2; nunca jueves 1')

    def test_next_choice_preserves_playing_block_and_resets_after_use(self):
        self.run_fixture('enlatados-pcm.py','PASS PCM Enlatados próximo pase: conserva bloque actual', '--next')

    def test_pausing_cancels_pending_but_keeps_playing_block(self):
        self.run_fixture('enlatados-pcm.py','PASS PCM Enlatados desactivado:', '--pause')

    def test_retarded_show_respects_live_url_without_disabling_explicit_interruptions(self):
        for mode in ('wait', 'immediate', 'manual', 'tone', 'expiry'):
            with self.subTest(mode=mode):
                self.run_fixture('enlatado-retransmision-pcm.py', f'PASS Enlatado URL {mode}:', mode)

    def test_synced_same_name_reads_new_pcm_at_next_pass(self):
        self.run_fixture('enlatados-pcm.py','PASS PCM Enlatados sincronizado:', '--sync')

    def test_real_pcm_with_live_folder_projection(self):
        for scenario in ('live-delete','live-pending','live-once','live-date'):
            with self.subTest(scenario=scenario):
                self.run_fixture('enlatados-pcm.py',f'PASS PCM Enlatados {scenario}:', '--'+scenario)

    def test_planner_pause_leaves_other_managers_on_air(self):
        self.run_fixture('enlatados-pcm.py','PASS PCM pausa Planificador:', '--planner-paused')

    def test_tocks_and_promos_still_follow_own_clocks_during_pause(self):
        self.run_fixture('enlatados-pcm.py','PASS PCM pausa Planificador: Tocks y Promos', '--autonomous-clocks')

    def test_specific_date_sounds_once_over_weekly_slot(self):
        self.run_fixture('enlatados-pcm.py','PASS PCM Enlatados por fecha:', '--dated')

    def test_local_pcm_from_scheduled_rss_after_prefetch_and_nested_random_folder(self):
        output = self.run_fixture('enlatados-rss-pcm.py','PASS PCM RSS Enlatados: precarga íntegra y reproducción local')
        self.assertIn('PASS PCM carpeta aleatoria Enlatados: un solo archivo dos niveles por debajo',output)
        self.assertIn('PASS metadatos Enlatados: nombres del programa al sonar',output)
