import os
from pathlib import Path
import subprocess
import sys
import unittest

from scheduler_handoff import saved_handoff_seconds


class SchedulerHandoffSettings(unittest.TestCase):
    def test_saved_values_keep_inheritance_distinct_from_zero(self):
        for invalid in (None, True, '', '0.5', float('nan'), float('inf')):
            self.assertIsNone(saved_handoff_seconds(invalid))
        self.assertEqual(saved_handoff_seconds(0), 0)
        self.assertEqual(saved_handoff_seconds(.1251), .13)
        self.assertEqual(saved_handoff_seconds(33), 30)

    def test_real_dialog_has_one_transition_control_and_keeps_rollback_values(self):
        root = Path(__file__).resolve().parents[1]
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen')
        env['PYTHONPATH'] = os.pathsep.join(filter(None, (str(root), env.get('PYTHONPATH'))))
        probe = root / 'packaging' / 'diagnostics' / 'fundidos-controles.py'
        result = subprocess.run([sys.executable, '-X', 'faulthandler', str(probe)],
                                cwd=root, env=env, capture_output=True, text=True,
                                encoding='utf-8', errors='replace', timeout=25)
        self.assertEqual(result.returncode, 0, result.stdout + '\n' + result.stderr)


if __name__ == '__main__':
    unittest.main(verbosity=2)
