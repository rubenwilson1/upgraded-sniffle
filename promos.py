"""Reloj y selección de promos. Nunca toma cuñas, rellenos ni jingles."""
from collections import deque
from datetime import date, time
import os
from random import shuffle

from programme_exclusions import excluded

AUDIO = 'Reproducir Archivo de Audio...'
AUDIO_EXTENSIONS = {'.mp3', '.wav', '.ogg', '.flac', '.aac', '.m4a', '.wma', '.opus', '.alac', '.aiff', '.aif'}
FILE = 'file'
FOLDER = 'folder'
ROT = 'rotation'


def config_from(value):
    source = value if isinstance(value, dict) else {}
    return dict(enabled=bool(source.get('enabled', False)),
                items=[row for row in (source.get('items') or []) if isinstance(row, dict)],
                schedules=[row for row in (source.get('schedules') or []) if isinstance(row, dict)],
                exclusions=source.get('exclusions') if isinstance(source.get('exclusions'), dict) else {})


def offers(config, now, seen):
    """Same one-minute recovery window as scheduled advertising."""
    if not config['enabled'] or excluded(now, config['exclusions']):
        return []
    result = []
    for row in config['schedules']:
        try:
            at = time.fromisoformat(row['time'])
            days = {int(d) - 1 for d in row['days'].split(',')}
            quantity = int(row['quantity'])
            wait_m, wait_s = (int(row.get(k, 0)) for k in ('wait_minutes','wait_seconds'))
            if not row.get('name') or at.tzinfo or at.microsecond or not 1 <= quantity <= 999:
                continue
            if not 0 <= wait_m <= 60 or not 0 <= wait_s <= 59:
                continue
        except (AttributeError, KeyError, ValueError, TypeError):
            continue
        scheduled_at = now.replace(hour=at.hour, minute=at.minute, second=at.second, microsecond=0)
        if now.weekday() not in days or not 0 <= (now - scheduled_at).total_seconds() < 60 or excluded(scheduled_at, config['exclusions']):
            continue
        key = (now.date(), row.get('_editor_schedule_group') or row['name'], at.isoformat())
        if key in seen:
            continue
        seen.add(key)
        immediate = bool(row.get('immediate'))
        result.append(dict(name='Promos: ' + row['name'], action=AUDIO, kind='Normal', priority='Baja',
                           immediate=immediate, wait_minutes=0 if immediate else wait_m,
                           wait_seconds=0 if immediate else wait_s, _promo_quantity=quantity,
                           _promo_scheduled_at=scheduled_at))
    return result


def eligible_event(config, event, now):
    return config['enabled'] and not excluded(now, config['exclusions']) and not excluded(event['_promo_scheduled_at'], config['exclusions'])


def validity_date(value):
    """Date = fixed bound; (month,day) = annually repeated calendar bound."""
    if value is None or value=='':
        return None
    if not isinstance(value,str):
        raise ValueError('Fecha de vigencia no válida')
    if len(value)==5:
        parsed=date.fromisoformat('2000-'+value)
        if parsed.isoformat()[5:]!=value:
            raise ValueError('Fecha anual no válida')
        return parsed.month,parsed.day
    parsed=date.fromisoformat(value)
    if parsed.isoformat()!=value:
        raise ValueError('Fecha de vigencia no válida')
    return parsed


def item_eligible(item, now):
    """Inclusive fixed/annual bounds, checked when the item would actually air."""
    if not item.get('enabled',True):
        return False
    today = now.date()
    try:
        start,end = (validity_date(item.get(key)) for key in ('starts','expires'))
    except ValueError:
        return False
    month_day=today.month,today.day
    if isinstance(start,tuple) and isinstance(end,tuple) and start>end:
        # Recurring seasons may cross New Year, unlike two absolute dates.
        return month_day>=start or month_day<=end
    return ((start is None or (month_day if isinstance(start,tuple) else today)>=start)
            and (end is None or (month_day if isinstance(end,tuple) else today)<=end))


def select_tanda(items, quantity, last_path=None, *, isfile=os.path.isfile, folder_files=None,
                 randomize=shuffle, rotation_next=None, now=None, selected_sources=None):
    """Rota las fuentes; baraja cada carpeta y no repite pistas en la tanda."""
    if folder_files is None:
        from media_probe_native import audio_files
        folder_files = lambda folder: audio_files(folder, sorted(AUDIO_EXTENSIONS)) or []
    sources = {}
    for row in items:
        path = row.get('path')
        if not row.get('enabled', True) or (now is not None and not item_eligible(row,now)) or not isinstance(path, str) or not path or not os.path.isabs(path):
            continue
        key = os.path.normcase(os.path.normpath(path))
        if key in sources:
            continue
        if row.get('kind', FILE) == ROT:
            if rotation_next is not None and path.lower().endswith('.rot') and isfile(path):
                sources[key] = (path, None)  # resolve only if this source reaches a slot
            continue
        if row.get('kind', FILE) == FOLDER:
            tracks = [p for p in folder_files(path) if os.path.isabs(p)
                      and os.path.splitext(p)[1].lower() in AUDIO_EXTENSIONS]
            randomize(tracks)
        else:
            tracks = [path] if os.path.splitext(path)[1].lower() in AUDIO_EXTENSIONS and isfile(path) else []
        if tracks:
            sources[key] = (path, deque(tracks))
    entries = list(sources.values())
    if last_path is not None:
        key = os.path.normcase(os.path.normpath(last_path))
        if key in sources:
            index = list(sources).index(key) + 1
            entries = entries[index:] + entries[:index]
    queue = deque(entries)
    chosen, played = [], set()
    cursor = last_path
    while queue and len(chosen) < quantity:
        source, tracks = queue.popleft()
        if tracks is None:
            path = rotation_next(source)
            tracks = deque([path] if isinstance(path,str) and os.path.isabs(path)
                           and os.path.splitext(path)[1].lower() in AUDIO_EXTENSIONS else [])
        while tracks:
            track = tracks.popleft()
            key = os.path.normcase(os.path.normpath(track))
            if key in played or not isfile(track):
                continue
            played.add(key)
            chosen.append(track)
            if selected_sources is not None:
                selected_sources[track] = source
            cursor = source
            break
        if tracks:
            queue.append((source, tracks))
    return tuple(chosen), cursor
