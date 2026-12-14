"""Vistas previas de publicidad; este módulo no abre la salida de emisión."""
from datetime import date, time


def inside(now, days, start, end):
    start, end = time.fromisoformat(start), time.fromisoformat(end)
    t, day = now.time(), now.weekday()
    if start == end:
        return day in days
    if start < end:
        return day in days and start <= t < end
    return (day in days and t >= start) or ((day - 1) % 7 in days and t < end)


def eligible(spot, now):
    if not spot.get('enabled', True):
        return False
    first, last = spot.get('starts'), spot.get('expires')
    today = now.date()
    if (first and today < date.fromisoformat(first)) or (last and today > date.fromisoformat(last)):
        return False
    return any(inside(now, window['days'], window['start'], window['end'])
               for window in spot.get('windows', ()))


def preview(block, spots, now):
    active = sorted((spot for spot in spots if eligible(spot, now)), key=lambda item: -int(item.get('priority', 0)))
    if not active:
        return [], list(block.get('actions', ()))
    steps, unresolved = [], []
    def append_position(position, name, path):
        steps.append(('audio', position, name, path))
        steps.extend(('acción', position, a['kind'], a['value']) for a in block.get('actions', ()) if a.get('after') == position)
    if block.get('opening'):
        steps.append(('audio', 0, 'Jingle de inicio', block['opening']))
    position = 0
    if block.get('opening2'):
        position += 1
        append_position(position, 'Segundo inicio', block['opening2'])
    for spot in active:
        position += 1
        append_position(position, spot['name'], spot['path'])
    for action in block.get('actions', ()):
        after = action.get('after')
        if isinstance(after, int) and not 1 <= after <= position:
            unresolved.append(action)
        elif after == 'closing':
            steps.append(('cierre', action.get('time',''), action['kind'], action['value']))
    return steps, unresolved


def first_action(schedule, *, hourly_voice=False, busy=False):
    if hourly_voice:
        return 'Espera a que termine la locución horaria'
    if busy and not schedule.get('immediate'):
        return 'Espera a que termine lo que está sonando'
    return 'Inicio inmediato' if schedule.get('immediate') else 'Inicio cuando quede libre'


def closing_seconds(value):
    """Tiempo transcurrido desde el primer audio real del bloque, no de reloj."""
    if not value:
        return None
    minutes, seconds = map(int, value.split(':'))
    if minutes < 0 or not 0 <= seconds < 60:
        raise ValueError('Tiempo de cierre inválido')
    return 60 * minutes + seconds


def closing_timer(value, *, actual_start, monotonic_now):
    seconds = closing_seconds(value)
    if seconds is None or actual_start is None:
        return None
    return max(0, seconds - max(0, monotonic_now - actual_start))
