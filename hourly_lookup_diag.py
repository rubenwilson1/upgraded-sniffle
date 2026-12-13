"""Failure-only, metadata-only diagnostic of scheduled announcement paths."""
import logging
import os
import stat


def _status(path, expect):
    try:
        mode = os.stat(path).st_mode
    except OSError as exc:
        return f'{type(exc).__name__}(winerror={getattr(exc, "winerror", None)}, errno={exc.errno})'
    except ValueError:
        return 'ruta no válida'
    return 'existe' if expect(mode) else 'tipo de archivo distinto'


def describe_lookup_failure(when, profile, names, folders, issues):
    """Called only after the normal lookup fails. Never opens a recording."""
    records = []
    for label, folder in folders:
        if not folder:
            records.append((label, 'sin configurar'))
            continue
        result = _status(folder, stat.S_ISDIR)
        resolved = os.path.abspath(folder)
        candidates = [(name, _status(os.path.join(folder, name), stat.S_ISREG)) for name in names]
        records.append((label, folder, resolved, result, candidates, issues.get(folder)))
    logging.getLogger('programme').error(
        'Locución horaria no encontrada: hora=%s perfil=%r nombres=%r carpetas=%r',
        when.isoformat(timespec='seconds'), profile, names, records)
