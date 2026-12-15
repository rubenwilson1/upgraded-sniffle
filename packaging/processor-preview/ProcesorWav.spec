# Standalone file preview: deliberately not the Broadcaster spec.
from pathlib import Path
import os

source = Path(SPECPATH).resolve().parents[1]
dll = Path(os.environ['SRB_PREVIEW_MULTIBAND_DLL']).resolve(strict=True)
if dll.name.lower() != 'multiband.dll':
    raise ValueError('Expected standalone Windows multiband.dll')
a = Analysis([str(source / 'processor_preview.py')], pathex=[str(source)],
             binaries=[(str(dll), '.')], datas=[], hiddenimports=[],
             excludes=['PySide6.QtMultimedia', 'PySide6.QtNetwork'], noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True,
          name='ProcesorPruebaWav', console=False, upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name='ProcesorPruebaWav', upx=False)
