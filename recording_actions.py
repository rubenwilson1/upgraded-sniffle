"""Validation for separate start and stop rules in the local recorder."""
import datetime as dt
import re

SETTINGS_KEY = 'automatic_recording_actions'
ACTIONS = (('start', 'Iniciar grabación'), ('stop', 'Detener grabación'))
_CLOCK = re.compile(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]')
_DATE = re.compile(r'[0-9]{4}-[0-9]{2}-[0-9]{2}')


def parse_times(raw):
    if isinstance(raw, str):
        raw = [part.strip() for part in raw.split(',')]
    if not isinstance(raw, list) or not raw or any(not isinstance(t, str) or not _CLOCK.fullmatch(t) for t in raw):
        raise ValueError('Escribe una o varias horas válidas en formato HH:MM, separadas por comas.')
    return sorted(set(raw))



def clock_grid(hours, minutes):
    def values(text, limit, label):
        parts = [value.strip() for value in text.split(',')]
        if any(not re.fullmatch(r'[0-9]{1,2}', value) or int(value) > limit for value in parts):
            raise ValueError(f'Escribe {label} de 0 a {limit} y usa comas para separarlos.')
        return sorted({int(value) for value in parts})
    hs, ms = values(hours, 23, 'horas'), values(minutes, 59, 'minutos')
    return [f'{hour:02d}:{minute:02d}' for hour in hs for minute in ms]


def as_grid(times):
    if not times:
        return '', '0'
    hs = sorted({int(time[:2]) for time in times})
    ms = sorted({int(time[3:]) for time in times})
    if len(times) != len(hs) * len(ms):
        return None
    return ', '.join(map(str, hs)), ', '.join(map(str, ms))


def action_groups(raw):
    groups, by_id = [], {}
    for row in action_rows(raw):
        group_id = row.get('group_id')
        if group_id is None or group_id not in by_id:
            group = dict(name=row['name'], active=row['active'], slots=[])
            if group_id is not None:
                group['group_id'] = group_id
                by_id[group_id] = group
            groups.append(group)
        else:
            group = by_id[group_id]
        group['slots'].append(row)
    return groups


def flatten_groups(groups):
    return action_rows([dict(slot, name=group['name'], active=group['active'], group_id=group.get('group_id'))
                        for group in groups for slot in group['slots']])


def validated_action(row):
    if not isinstance(row, dict):
        raise ValueError('Regla de grabación inválida.')
    name, action = str(row.get('name') or '').strip(), row.get('action')
    if not name or action not in dict(ACTIONS):
        raise ValueError('Indica el nombre y la acción de la regla.')
    times = parse_times(row.get('times'))
    days, dates = row.get('days', []), row.get('dates', [])
    if not isinstance(days, list) or any(type(d) is not int or not 0 <= d <= 6 for d in days):
        raise ValueError('Selecciona días de la semana válidos.')
    if not isinstance(dates, list) or any(not isinstance(d, str) or not _DATE.fullmatch(d) for d in dates):
        raise ValueError('Escribe fechas completas en formato AAAA-MM-DD.')
    try:
        dates = sorted({dt.date.fromisoformat(date).isoformat() for date in dates})
    except ValueError:
        raise ValueError('Hay una fecha inválida. Usa AAAA-MM-DD.') from None
    if not days and not dates:
        raise ValueError('Marca algún día o añade al menos una fecha.')
    result = dict(name=name, action=action, times=times, days=sorted(set(days)), dates=dates,
                  active=row.get('active', True) is True)
    group_id = row.get('group_id')
    if isinstance(group_id, str) and re.fullmatch(r'[a-z0-9-]{1,64}', group_id):
        result['group_id'] = group_id
    return result


def action_rows(raw):
    rows = []
    for row in raw if isinstance(raw, list) else ():
        try:
            rows.append(validated_action(row))
        except ValueError:
            continue
    return rows


def due_actions(now, rows):
    day, minute = now.date(), now.strftime('%H:%M')
    return {row['action'] for row in rows if row['active'] and minute in row['times']
            and (day.weekday() in row['days'] or day.isoformat() in row['dates'])}
