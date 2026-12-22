"""Run offline fixtures using the just-installed program's bytecode and mixer.

The normal installed GUI is started separately by the installer smoke test.
Here the host interpreter supplies Qt and the PCM sink; every application
module used by the fixture must come from the installer, not the checkout.
"""
from argparse import ArgumentParser
import hashlib
import importlib.abc
import importlib.util
import marshal
import os
from pathlib import Path
import runpy
import sys
import tempfile

from PyInstaller.archive.readers import CArchiveReader

class InstalledModules(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    def __init__(self, exe, checkout):
        self.bundle = CArchiveReader(str(exe))
        archives = [key for key, spec in self.bundle.toc.items() if spec[-1] == 'z']
        if len(archives) != 1:
            raise RuntimeError(f'Expected one frozen module archive: {archives}')
        self.pyz = self.bundle.open_embedded_archive(archives[0])
        self.products = {item.stem for item in checkout.glob('*.py')}
        self.install = exe.parent
        self.executed = set()
        if sys.platform == 'win32':
            self.runtime = self.install / '_internal'
            self.dll = self.runtime / 'srb_audio.dll'
        else:
            self.runtime = self.install
            self.dll = self.runtime / 'libsrb_audio.so'
        if not self.dll.is_file():
            raise RuntimeError(f'No installed mixer: {self.dll}')

    def find_spec(self, fullname, path=None, target=None):
        if fullname not in self.products:
            return None
        if fullname != 'main_app' and fullname not in self.pyz.toc:
            raise ModuleNotFoundError(f'Application module {fullname} is missing from the installed package')
        folder = self.install if fullname == 'main_app' else self.runtime
        return importlib.util.spec_from_file_location(fullname, folder / f'{fullname}.py', loader=self)

    def create_module(self, spec):
        return None

    def exec_module(self, module):
        name = module.__name__
        code = marshal.loads(self.bundle.extract(name)) if name == 'main_app' else self.pyz.extract(name)
        exec(code, vars(module))
        self.executed.add(name)

p = ArgumentParser()
p.add_argument('exe',type=Path)
p.add_argument('scenario',choices=('fundidos-encadenados','fundidos-encadenados-tarde','jingles-tonos-prioridad','enlatados'))
a = p.parse_args()
fixtures = Path(__file__).resolve().parent
checkout = fixtures.parents[1]
exe = a.exe.resolve(strict=True)
loader = InstalledModules(exe,checkout)
if sys.platform == 'win32' and (os.environ.get('GITHUB_ACTIONS') != 'true' or os.environ.get('RUNNER_ENVIRONMENT') != 'github-hosted'):
    raise RuntimeError('Disposable hosted Windows runner only')
if loader.products.intersection(sys.modules):
    raise RuntimeError('Product code loaded before the installed reader')
sys.meta_path.insert(0,loader)
sys._MEIPASS = str(loader.runtime)
if sys.platform=='win32':
    dll_directory = os.add_dll_directory(str(loader.runtime))
what = a.scenario
with tempfile.TemporaryDirectory(prefix='srb-packaged-fixture-',ignore_cleanup_errors=True) as tmp:
    os.environ.update(APPDATA=tmp,LOCALAPPDATA=tmp,SRB_MAIN_DATA_DIR=tmp)
    script = fixtures / ('enlatados-ui.py' if what=='enlatados' else 'publicidad-bloque.py')
    sys.argv[:] = [str(script)] if what=='enlatados' else [str(script),what]
    runpy.run_path(str(script),run_name='__main__')
required = ({'enlatados','enlatados_folder_state','enlatados_ui'} if what=='enlatados' else
            {'main_app','player','publicidad','publicidad_runtime','scheduled_audio_prep','native_mixer'})
assert required.issubset(loader.executed), required - loader.executed
if what!='enlatados':
    import native_mixer
    assert native_mixer._lib and Path(native_mixer._lib._name).resolve()==loader.dll.resolve()
with exe.open('rb') as stream:
    sha = hashlib.file_digest(stream,'sha256').hexdigest() if hasattr(hashlib,'file_digest') else hashlib.sha256(stream.read()).hexdigest()
print('PASS INSTALLED MODULES', what, sha, sorted(required), flush=True)
