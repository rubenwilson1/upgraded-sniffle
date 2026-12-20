"""Same-runner A/B with a deliberately late Qt callback; isolated synthetic PCM."""
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest


@unittest.skipUnless(sys.platform == 'win32' and os.environ.get('RUNNER_ENVIRONMENT') == 'github-hosted',
                     'Disposable Windows CI only')
class SameRunnerVoiceHold(unittest.TestCase):
    def test_589_and_590_under_identical_ui_hold(self):
        root=Path(__file__).resolve().parents[1]
        src=root/'main_app.py'
        original=src.read_bytes()
        source_590=subprocess.check_output(['git','show','796fb2e3e370efbae37d1a8ed83b9e0ffbacdb33:main_app.py'],cwd=root)
        self.assertNotEqual(original,source_590)
        versions={'589': original, '590': source_590}
        fixtures={
            'cold-news': ('informativo-hourly-pcm.py', ('--hour-format','12','--directo','--retardado','--boletin-frio'), {}),
            'long-m3u': ('latency-event-bridges.py',('hora','150'), dict(SRB_FIXTURE_EVENT_M3U='1',
                        SRB_FIXTURE_M3U_30MIN='1',SRB_FIXTURE_M3U_PRINCIPAL='1',SRB_FIXTURE_NEXT_MP3='1',SRB_LAB_VOICE_MS='2900')),
        }
        try:
            for fixture,(script,args,extra) in fixtures.items():
                for ms in (0, 350):
                    for version in (('589','590') if ms==0 else ('590','589')):
                        src.write_bytes(versions[version])
                        env=dict(os.environ,QT_QPA_PLATFORM='offscreen',PYTHONDONTWRITEBYTECODE='1',
                                 PYTHONPYCACHEPREFIX=str(root/('.cache-hold-'+version)),SRB_LAB_UI_HOLD_MS=str(ms),
                                 OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1')
                        env.update(extra)
                        p=subprocess.run([sys.executable,'-u',str(root/'packaging'/'diagnostics'/script),*args],cwd=root,env=env,
                                         capture_output=True,text=True,errors='replace',timeout=55)
                        telemetry=[json.loads(l.split('HANDOFF-DIAG ',1)[1]) for l in p.stdout.splitlines() if l.startswith('HANDOFF-DIAG ')]
                        self.assertEqual(len(telemetry),1,p.stdout+'\n'+p.stderr)
                        d=telemetry[0];self.assertEqual(any(e[1]=='lab.ui.hold.start' for e in d['events']),bool(ms),d)
                        print('HOLD-RESULT '+json.dumps(dict(fixture=fixture,app=version,inject_ms=ms,exit=p.returncode,measurement=d)),flush=True)
                        if fixture=='long-m3u':
                            summary=[json.loads(l) for l in p.stdout.splitlines() if l.startswith('{"mode":')]
                            self.assertEqual(len(summary),1,p.stdout+'\n'+p.stderr)
                            print('HOLD-M3U '+json.dumps(dict(fixture=fixture,app=version,inject_ms=ms,nominal=summary[0]['nominal_gaps_ms'])),flush=True)
                        elif p.returncode:
                            print('HOLD-STRICT '+p.stderr.strip(),flush=True)
        finally:
            src.write_bytes(original)
