"""Windows-only UI benchmark on exact 683, with no installed profile or destinations."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
SOURCE='bc60e0f58fe59de3349e273c5ae5ca2080a9f172'


class UIWindowsPCM(unittest.TestCase):
    def test_exact_683(self):
        self.assertEqual(sys.platform,'win32')
        self.assertEqual(os.environ.get('RUNNER_ENVIRONMENT'),'github-hosted')
        with tempfile.TemporaryDirectory(prefix='srb-683-window-proof-') as tmp:
            path=Path(tmp)/'683'
            subprocess.run(['git','worktree','add','--detach',str(path),SOURCE],cwd=ROOT,check=True)
            try:
                self.assertEqual(subprocess.check_output(['git','rev-parse','HEAD'],cwd=path,text=True).strip(),SOURCE)
                for asset in ('srb_audio.dll','libssl-3-x64.dll','libcrypto-3-x64.dll','ffmpeg.exe'):
                    shutil.copy2(ROOT/asset,path/asset)
                monitor_build=Path(tmp)/'monitor-build'
                monitor_source=ROOT/'packaging/diagnostics/monitor_clock'
                subprocess.run(['cmake','-S',str(monitor_source),'-B',str(monitor_build),'-A','x64'],check=True,timeout=45)
                subprocess.run(['cmake','--build',str(monitor_build),'--config','Release'],check=True,timeout=60)
                lab_dll=monitor_build/'Release'/'srb_lab_monitor.dll'
                self.assertTrue(lab_dll.is_file(),lab_dll)
                env=dict(os.environ,PYTHONUTF8='1',QT_QPA_PLATFORM='windows',SRB_NATIVE_MONITOR_LAB=str(lab_dll))
                # Only Options/idle here. The Windows minimize/restore result belongs to the earlier benchmark.
                probe=ROOT/'packaging/diagnostics/683-window-pcm-audit.py'
                standard=('--carga','--procesor','--native-monitor')
                reference=standard+('--reference-monitor-clock',)
                cases=[('cal-standard-idle','reposo',standard),
                       *[(f'cal-reference-idle-{index}','reposo',reference) for index in range(1,4)],
                       ('cal-reference-unloaded','opciones-densas',
                        ('--procesor','--trace-options','--native-monitor','--reference-monitor-clock'))]
                for index in range(1,4):
                    for mode in (('none','yield') if index % 2 else ('yield','none')):
                        cases.append((f'dense-pressure-reference-{mode}-{index}','opciones-densas',
                                      (*reference,'--trace-options','--options-checkpoint',mode)))
                def idle_valid(row):
                    out=row['outputs']['monitor']
                    delta=row['phases']['monitor_output_delta']
                    return (not out['silence_at_ms'] and not any(out['phase_discontinuities'])
                            and not out['late_intervals'] and not any(delta.values())
                            and not row['queue_drops'].get('monitor'))
                results=[]
                for label,case,opts in cases:
                    if label=='cal-reference-unloaded':
                        controls=[row for row in results if row['group'].startswith('cal-reference-idle-')]
                        passed=len(controls)==3 and all(idle_valid(row) for row in controls)
                        print('MONITOR-REFERENCE-GATE',json.dumps(dict(passed=passed,
                              valid=sum(idle_valid(row) for row in controls),expected=3)),flush=True)
                        if not passed:
                            self.assertEqual(len(results),4,'Missing calibration records')
                            return  # No opening comparison without a valid reference clock.
                    with self.subTest(group=label,case=case):
                        args=[sys.executable,'-u',str(probe),case,'--product-root',str(path),'--mmcss','--dense-list',*opts]
                        run=subprocess.run(args,cwd=path,env=env,capture_output=True,encoding='utf8',errors='replace',timeout=40)
                        print('WINDOW-RAW',label,case,run.returncode,run.stdout,run.stderr,flush=True)
                        self.assertEqual(run.returncode,0,run.stdout+run.stderr)
                        val=next(x for x in run.stdout.splitlines() if x.startswith('SRB-UI-PCM '))
                        row=dict(group=label,case=case,**json.loads(val.split(' ',2)[2]))
                        results.append(row)
                        print('WINDOW-CASE',json.dumps(row),flush=True)
                print('WINDOW-RESULT',json.dumps(results),flush=True)
                self.assertEqual(len(results),len(cases))
                candidates=[row['phases']['widget_signature'] for row in results if row['case']=='opciones-densas']
                self.assertTrue(candidates and all(x==candidates[0] for x in candidates),candidates)
            finally:
                subprocess.run(['git','worktree','remove','--force',str(path)],cwd=ROOT,check=True)
