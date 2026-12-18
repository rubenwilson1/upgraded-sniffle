"""Reloj y selección de promos. Nunca toma cuñas, rellenos ni jingles."""
from datetime import time
import os

from programme_exclusions import excluded

AUDIO = 'Reproducir Archivo de Audio...'
AUDIO_EXTENSIONS = {'.mp3', '.wav', '.ogg', '.flac', '.aac', '.m4a', '.wma', '.opus', '.alac', '.aiff', '.aif'}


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


def select_tanda(items, quantity, last_path=None, *, isfile=os.path.isfile):
    """Avanza de forma circular. No repite un archivo dentro de una tanda."""
    unique = {}
    for row in items:
        path = row.get('path')
        if not row.get('enabled', True) or not isinstance(path, str) or not path or not os.path.isabs(path) or os.path.splitext(path)[1].lower() not in AUDIO_EXTENSIONS:
            continue
        key = os.path.normcase(os.path.normpath(path))
        if key not in unique and isfile(path):
            unique[key] = path
    files = list(unique.values())
    if not files:
        return (), last_path
    if last_path in files:
        index = files.index(last_path) + 1
        files = files[index:] + files[:index]
    chosen = tuple(files[:quantity])
    return chosen, chosen[-1] if chosen else last_path
