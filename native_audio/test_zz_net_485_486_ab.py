"""Run the same three localhost regressions against 485 and 486 on one Windows VM."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import urllib.request

BASE = '81d606ef2618934784b00a162cfb4a277895abb5'
CANDIDATE = '315bfd53112d96c6bb0c6f69c39e288463cf9435'
TESTS = (
 'native_audio.test_encoder_session.NativeEncoderSessionTests.test_close_is_clean',
 'native_audio.test_encoder_session.NativeEncoderSessionTests.test_shoutcast_open_flow',
 'native_audio.test_integrated_server.IntegratedServerTests.test_icecast_source_to_listener',
)
URL = 'https://github.com/rubenwilson1/ServiciosRadioBroadcaster-Updates/releases/download/v1.70.485-dev/ServiciosRadioBroadcaster_Setup_DEV.exe'
SHA = 'be17148c678904a4df754728ed2d149462584c6c1478ce09e83ed7558363ce2d'
BATCH=8

@unittest.skipUnless(sys.platform == 'win32' and os.environ.get('RUNNER_ENVIRONMENT') == 'github-hosted' and os.environ.get('GITHUB_REF_NAME') == 'ensayo-red-485-486', 'disposable Windows A/B branch only')
class NetworkComparison(unittest.TestCase):
    def test_compare_unmodified_regressions(self):
        here = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory(prefix='srb-net-ab-') as td:
            root=Path(td)
            exe, app = root/'setup.exe', root/'installed-485'
            with urllib.request.urlopen(URL,timeout=80) as response, exe.open('wb') as dst:
                while chunk := response.read(1024*1024): dst.write(chunk)
            with exe.open('rb') as stream: self.assertEqual(hashlib.file_digest(stream,'sha256').hexdigest(), SHA)
            subprocess.run([str(exe),'/VERYSILENT','/SUPPRESSMSGBOXES','/NOICONS','/NORESTART','/DIR='+str(app)],check=True,timeout=180)
            self.assertEqual(json.loads((app/'build_info.json').read_text(encoding='utf-8-sig'))['commit'],BASE)
            dll=next(app.rglob('srb_audio.dll')); dll_dir=str(dll.parent)
            import shutil
            candidate_dll=here/'srb_audio.dll'
            self.assertTrue(candidate_dll.is_file(), 'same runner candidate DLL missing')
            print('DLL hashes', {name:hashlib.sha256(path.read_bytes()).hexdigest() for name,path in [('485',dll),('486',candidate_dll)]},flush=True)
            paths={ '485':root/'source-485','486':root/'source-486' }
            for label, rev in [('485',BASE),('486',CANDIDATE)]:
                subprocess.run(['git','fetch','--depth','1','origin',rev],cwd=here,check=True,timeout=30)
                archive = root/f'{label}.zip'
                subprocess.run(['git','archive','--format=zip',f'--output={archive}',rev],cwd=here,check=True,timeout=20)
                import zipfile
                with zipfile.ZipFile(archive) as z: z.extractall(paths[label])
                # Use the exact shipped 485 DLL and the newly built candidate
                # DLL; dependencies are present in the installed 485.
                for binary in Path(dll_dir).glob('*.dll'):
                    if binary.name == 'srb_audio.dll' or binary.name.startswith(('libcrypto','libssl')):
                        shutil.copy2(binary,paths[label]/binary.name)
                if label=='486': shutil.copy2(candidate_dll,paths[label]/candidate_dll.name)
            stats={}
            # Intentionally retain test failures as data, with no wrapper retries.
            for iteration in range(BATCH):
                for label in (('485','486') if iteration%2==0 else ('486','485')):
                    profile = root/f'profile-{iteration}-{label}';profile.mkdir()
                    env=dict(os.environ,SRB_PROFILE_DIR=str(profile),PYTHONUTF8='1',QT_QPA_PLATFORM='offscreen',LOCALAPPDATA=str(profile),APPDATA=str(profile))
                    proc=subprocess.run([sys.executable,'-m','unittest','-v',*TESTS],cwd=paths[label],env=env,capture_output=True,text=True,timeout=35)
                    txt=proc.stdout+'\n'+proc.stderr
                    self.assertIn('Ran 3 tests',txt,txt)
                    self.assertNotIn('skipped=',txt,txt)
                    stats[iteration,label]=proc.returncode
                    print(f'PAIR {iteration} {label} exit={proc.returncode}\n{txt}',flush=True)
            print('AB TOTALS', {label: sum(bool(stats[i,label]) for i in range(BATCH)) for label in paths},flush=True)
