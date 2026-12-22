"""Choose the configured Lego client's CLI without migrating its stored data."""
import json
from pathlib import Path
import re
import subprocess


_VERSION = re.compile(r'^lego version v?(\d+)\.\d+\.\d+(?:[-+][\w.+-]+)?(?:\s|$)', re.I | re.M)


def lego_major(executable):
    try:
        result = subprocess.run([str(executable), '--version'], stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, timeout=8,
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError('No se pudo comprobar la versión de Lego.') from exc
    found = _VERSION.search(result.stdout.decode('utf-8', errors='replace')) if not result.returncode else None
    if not found or found[1] not in ('4', '5'):
        raise RuntimeError('Cliente Lego no compatible: se necesita la versión 4 o 5.')
    return int(found[1])


def _check_storage(folder, host, major):
    # v5 changes the Lego account/resource files. Detect an existing store
    # of the other version instead of rewriting or migrating it in place.
    records = list((folder / 'accounts').glob('*/*/account.json'))
    resource = folder / 'certificates' / (host + '.json')
    if resource.exists():
        records.append(resource)
    for record in records:
        try:
            data = json.loads(record.read_text(encoding='utf-8'))
            if not isinstance(data, dict):
                raise ValueError
        except (OSError, UnicodeError, ValueError) as exc:
            raise RuntimeError('No se pudo verificar el almacén de Lego. No se modificó.') from exc
        if major == 5:
            other_version = (not data.get('origin') and
                             (data.get('domain') or (record.parent / 'keys').is_dir()))
        else:
            other_version = data.get('origin') in ('command', 'migration', 'configuration')
        if other_version:
            raise RuntimeError('El almacén ACME es de otra versión de Lego. '
                               'Usa su cliente original o prepara una copia para migrarla fuera de emisión.')


def lego_command(executable, folder, email, host, *, renew_days=30, profile=None):
    """Build HTTP-01 arguments for issuance or renewal, leaving all files alone."""
    major = lego_major(executable)
    folder = Path(folder)
    _check_storage(folder, host, major)
    existing = (folder / 'certificates' / (host + '.crt')).is_file()
    options = ['--path', str(folder), '--email', email, '--domains', host, '--accept-tos', '--http']
    if profile:
        options.extend(['--profile', profile])
    if major == 5:
        if existing:
            options.extend(['--renew-days', str(renew_days)])
        return [str(executable), 'run', *options]
    return [str(executable), *options, *(['renew', '--days', str(renew_days)] if existing else ['run'])]
