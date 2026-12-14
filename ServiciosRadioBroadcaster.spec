# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_all

from pathlib import Path
import os
root = Path(SPECPATH)
datas = []
binaries = [(str(root / name), ".") for name in ("ffmpeg.exe", "srb_audio.dll") if (root / name).is_file()]
# Both native shells use the same DLL; frozen Python resolves these beside it.
for name in ("libssl-3-x64.dll", "libcrypto-3-x64.dll"):
    if (root / name).is_file():
        binaries.append((str(root / name), "."))
hiddenimports = ['accessible_output2', 'sounddevice', 'native_selfcheck', 'presentador', 'presentador_ui', 'soundfile', 'numpy', 'win32com.client', 'pythoncom', 'win32crypt']
tmp_ret = collect_all('accessible_output2')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('sounddevice')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('soundfile')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('PySide6')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]


tmp_ret = collect_all('av')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]

clock_fixture = os.environ.get("SRB_PACKAGED_CLOCK_TEST") == "1"
entry = "packaging/diagnostics/system-zone-pcm.py" if clock_fixture else "main_app.py"
app_name = "SrbPackagedClockDiagnostic" if clock_fixture else "ServiciosRadioBroadcaster"

a = Analysis(
    [entry],
    pathex=[str(root)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=app_name,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=clock_fixture,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name=app_name,
)
