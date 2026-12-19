"""Create a readable playlist snapshot without paths, URL tokens or metadata probes."""
import ntpath
import os
from pathlib import Path
import re
import tempfile
from urllib.parse import unquote, urlsplit


def readable_entry(entry):
    value = str(entry or '').strip()
    text = value.upper()
    if text.startswith(('[ALEATORIA]', 'RANDOMDIR://', '[RANDOMDIR:')):
        return 'Pista aleatoria'
    if text.startswith(('[DTMF:', '[SRB-TONE:', '[SRB-PIPS:')):
        return 'Tono'
    if text.startswith('[SILENCIO:'):
        return 'Silencio'
    if text == '[LOCUCIÓN HORARIA]':
        return 'Locución horaria'
    if '://' in value:
        if not value.lower().startswith('file://'):
            return 'Audio en línea'
        try:
            value = unquote(urlsplit(value).path)
        except ValueError:
            return 'Archivo de audio'
    name = ntpath.basename(value.split('?', 1)[0].rstrip('/\\'))
    if name.upper().startswith('SILENCIO_ZERO_'):
        return 'Silencio'
    title = ntpath.splitext(name)[0]
    return re.sub(r'\s+', ' ', title).strip() or 'Pista sin nombre'


def playlist_text(entries):
    return ''.join(f'{index}. {readable_entry(entry)}\n' for index, entry in enumerate(entries, 1))


def write_playlist_text(path, entries):
    """Replace a user-selected TXT atomically and never touch playlist session state."""
    destination = Path(path)
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=destination.parent, encoding='utf-8-sig', newline='\r\n',
                                         prefix='.srb-playlist-', suffix='.tmp', mode='w', delete=False) as out:
            temp = Path(out.name)
            out.write(playlist_text(entries))
        os.replace(temp, destination)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
