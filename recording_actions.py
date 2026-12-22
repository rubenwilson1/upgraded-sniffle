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
    return dict(name=name, action=action, times=times, days=sorted(set(days)), dates=dates,
                active=row.get('active', True) is True)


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
