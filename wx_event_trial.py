"""Opt-in editor bridge. No native process is given the profile or scheduler file."""
from pathlib import Path
import json
import os
import sys
import tempfile

PROFILE = 'wx-editor-ensayo'


def find_editor():
    if getattr(sys, 'frozen', False):
        folder = Path(sys.executable).resolve().parent
    else:
        folder = Path(__file__).resolve().parent
    exe = 'srb_wx_event_editor.exe' if os.name == 'nt' else 'srb_wx_event_editor'
    candidate = folder / exe
    return candidate if candidate.is_file() else None


def sanitise_patch(raw):
    if not isinstance(raw, dict) or set(raw) != {'name', 'category'}:
        raise ValueError('El editor devolvió campos que no estaban habilitados.')
    out = {}
    for key, value in raw.items():
        if not isinstance(value, str) or not value.strip() or len(value) > 200 or any(ord(ch) < 32 for ch in value):
            raise ValueError('El nombre y la categoría deben tener entre 1 y 200 caracteres.')
        out[key] = value.strip()
    return out


def edit_event(editor, event, execute, *, supervised=False):
    # Only send fields displayed in the trial; never pass unneeded arbitrary
    # event fields such as relay/auth info. Keep all noneditable values in host.
    subset = {key: event[key] for key in ('name','category','time','kind','disabled','immediate','priority','record_event') if key in event}
    subset['action'] = 'Reproducir Archivo de Audio...'
    with tempfile.TemporaryDirectory(prefix='srb-wx-event-') as temp:
        folder = Path(temp)
        source, result = folder/'input.json', folder/'result.json'
        source.write_text(json.dumps(subset, ensure_ascii=False), encoding='utf-8')
        status = execute(str(editor), '--broadcaster-bridge-selftest' if supervised else '--broadcaster-trial', str(source), str(result))
        if status == 2:
            return None
        if status or not result.is_file() or result.stat().st_size > 4096:
            raise RuntimeError('El editor wx no devolvió un cambio válido.')
        return sanitise_patch(json.loads(result.read_text(encoding='utf-8')))
