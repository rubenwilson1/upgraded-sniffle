"""End-to-end isolated integration with the compiled wxWidgets dialog."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

@unittest.skipUnless(sys.platform == 'win32' and os.environ.get('RUNNER_ENVIRONMENT') == 'github-hosted' and os.environ.get('GITHUB_REF_NAME') == 'ensayo-empaquetado-wx', 'disposable Windows wx integration only')
class WindowsWxHostTrial(unittest.TestCase):
    def test_roundtrip(self):
        root = Path(__file__).resolve().parents[1]
        vcpkg = Path(os.environ['VCPKG_INSTALLATION_ROOT'])
        def run(args, timeout=400, **kw):
            subprocess.run(args, cwd=root, check=True, timeout=timeout, **kw)
        run([str(vcpkg/'vcpkg.exe'),'install','wxwidgets:x64-windows-static'], timeout=1800)
        run(['cmake','-S','gui_wx','-B','wx-build','-A','x64',f'-DCMAKE_TOOLCHAIN_FILE={vcpkg}/scripts/buildsystems/vcpkg.cmake','-DVCPKG_TARGET_TRIPLET=x64-windows-static','-DCMAKE_MSVC_RUNTIME_LIBRARY=MultiThreaded'])
        run(['cmake','--build','wx-build','--config','Release'])
        run(['ctest','--test-dir','wx-build','-C','Release','-V','--no-tests=error'])
        shutil.copy2(root/'wx-build/Release/srb_wx_event_editor.exe',root/'srb_wx_event_editor.exe')
        with tempfile.TemporaryDirectory(prefix='srb-wx-host-') as tmp:
            deps = Path(tmp)/'dependencies'
            run([sys.executable,'-m','pip','install','--target',str(deps),'-r','requirements.txt'])
            profile = Path(tmp)/'profile'
            profile.mkdir()
            env = dict(os.environ,PYTHONPATH=str(deps),QT_QPA_PLATFORM='offscreen',LOCALAPPDATA=str(profile),APPDATA=str(profile),PYTHONUTF8='1')
            run([sys.executable,'packaging/diagnostics/wx-host-roundtrip.py','--profile','wx-editor-ensayo'], timeout=75, env=env)
            run([sys.executable,'-m','pip','install','--target',str(deps),'pyinstaller','pywinauto'])
            env['PATH']=str(deps/'bin')+os.pathsep+env['PATH']
            run([sys.executable,'-m','PyInstaller','--noconfirm','ServiciosRadioBroadcaster.spec'], timeout=420, env=env)
            package=root/'dist/ServiciosRadioBroadcaster'
            shutil.copy2(root/'srb_wx_event_editor.exe',package/'srb_wx_event_editor.exe')
            print('PACKAGED WX EXE bytes:',(package/'srb_wx_event_editor.exe').stat().st_size,flush=True)
            run([sys.executable,'packaging/diagnostics/wx-packaged-keyboard.py',str(package)], timeout=125, env=env)
