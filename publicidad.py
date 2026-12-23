"""Vistas previas de publicidad; este módulo no abre la salida de emisión."""
import os
from datetime import date, time
from programme_exclusions import excluded, publicidad_minute_excluded


def inside(now, days, start, end):
    start, end = time.fromisoformat(start), time.fromisoformat(end)
    t, day = now.time(), now.weekday()
    if start == end:
        return day in days
    if start < end:
        return day in days and start <= t < end
    return (day in days and t >= start) or ((day - 1) % 7 in days and t < end)


def eligible(spot, now, *, scheduled_at=None):
    if not spot.get('enabled', True):
        return False
    first, last = spot.get('starts'), spot.get('expires')
    today = now.date()
    if (first and today < date.fromisoformat(first)) or (last and today > date.fromisoformat(last)):
        return False
    slots = spot.get('scheduled_slots')
    if slots is not None:
        if scheduled_at is None:
            return False
        return (scheduled_at.weekday() in slots['days'] and scheduled_at.hour in slots['hours']
                and scheduled_at.minute in slots['minutes'])
    return any(inside(now, window['days'], window['start'], window['end'])
               for window in spot.get('windows', ()))


def expand_spots(spots, now, *, list_tracks=None, sample=None, rotation=None, scheduled_at=None):
    """Una selección por ocurrencia; el estado será del perfil, no del bloque."""
    if list_tracks is None:
        from presentador import list_audio as list_tracks
    if sample is None:
        from random import sample
    if rotation is None:
        rotation = {}
    entries = sorted(enumerate(spots), key=lambda pair: int(pair[1].get('priority', 0)))
    result = []
    for index, entry in entries:
        if not eligible(entry, now, scheduled_at=scheduled_at):
            continue
        if entry.get('kind') != 'folder':
            result.append(entry)
            continue
        library = list(dict.fromkeys(list_tracks(entry['path'])))
        if not library:
            continue
        key = entry.get('id') or f"{index}:{entry['path']}"
        state = rotation.setdefault(key, {'played':[], 'last':None})
        available = [path for path in library if path not in state['played']]
        if not available:
            state['played'] = []
            available = [path for path in library if path != state['last']] or library
        path = sample(available, 1)[0]
        state['played'].append(path)
        state['last'] = path
        result.append(dict(entry, kind='file', path=path))
    return result


LEGACY_JINGLES = (
    ('opening', 'legacy-opening', 'Jingle de inicio'),
    ('opening2', 'legacy-second', 'Segundo inicio'),
)


def legacy_jingle(block, key):
    """Project a saved opener into the unified editor without migrating data."""
    for field, anchor, name in LEGACY_JINGLES:
        if field != key:
            continue
        source = block.get(key + '_jingle')
        if isinstance(source, dict) and (source.get('file') or source.get('folders')):
            return dict(source, anchor=anchor, target=None)
        if block.get(key):
            return dict(name=name, anchor=anchor, target=None, file=block[key])
    return None


def jingle_caption(entry):
    if entry.get('file'):
        return entry['file']
    return 'Archivo aleatorio de: ' + ' | '.join(entry.get('folders', ()))


def legacy_jingle_path(block, key):
    if block.get(key + '_jingle'):
        return choose_jingle(legacy_jingle(block, key) or {})
    return block.get(key)


def preview(block, spots, now, *, list_tracks=None, sample=None, rotation=None, scheduled_at=None):
    exclusions = block.get("exclusions", {})
    if excluded(now, exclusions) or publicidad_minute_excluded(scheduled_at if scheduled_at is not None else now, exclusions):
        return [], []
    from copy import deepcopy
    active = expand_spots(spots, now, list_tracks=list_tracks, sample=sample, rotation=deepcopy(rotation),
                          scheduled_at=scheduled_at if scheduled_at is not None else now)
    if not active:
        return [], list(block.get('actions', ()))
    steps, unresolved = [], []
    jingles = block.get('jingles', ())
    def add_jingles(anchor, position, target=None, *, legacy_second=False):
        for entry in jingles:
            if legacy_second and not entry.get('includes_legacy_second'):
                continue
            if entry.get('anchor') != anchor or (target is not None and entry.get('target') != target):
                continue
            if entry.get('file') or entry.get('folders'):
                value = jingle_caption(entry)
                steps.append(('jingle', position, entry['name'], value))
    def append_position(position, name, path, *, legacy_second=False):
        add_jingles('before-position', position, position)
        steps.append(('audio', position, name, path))
        add_jingles('after-position', position, position, legacy_second=legacy_second)
        for action in block.get('actions', ()):
            if action.get('after') == position:
                add_jingles('before-tone', position, action['value'])
                steps.append(('acción', position, action['kind'], action['value']))
                add_jingles('after-tone', position, action['value'])
    add_jingles('opening', 0)
    first, second = (legacy_jingle(block,key) for key in ('opening','opening2'))
    if first:
        steps.append(('audio', 0, first['name'], jingle_caption(first)))
    position = 0
    if second:
        position += 1
        append_position(position, second['name'], jingle_caption(second), legacy_second=True)
    for spot in active:
        position += 1
        append_position(position, spot['name'], spot['path'])
    add_jingles('after-last-spot', position)
    for action in block.get('actions', ()):
        after = action.get('after')
        if isinstance(after, int) and not 1 <= after <= position:
            unresolved.append(action)
        elif after == 'closing':
            add_jingles('before-tone', 'cierre', action['value'])
            steps.append(('cierre', action.get('time',''), action['kind'], action['value']))
            add_jingles('after-tone', 'cierre', action['value'])
    return steps, unresolved


def first_action(schedule, *, hourly_voice=False, busy=False, playlist_playing=False):
    if hourly_voice:
        return 'Espera a que termine la locución horaria'
    if (busy or playlist_playing) and not schedule.get('immediate'):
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


def block_closing_time(block):
    """La duración del bloque va aparte de las acciones de cierre y de la espera."""
    duration = block.get('duration_seconds')
    if type(duration) is int and 0 < duration <= 59999:
        minutes, seconds = divmod(duration, 60)
        return f'{minutes:02d}:{seconds:02d}'
    # Los perfiles existentes conservan el cierre más temprano que ya tenían.
    previous = [action['time'] for action in block.get('actions', ())
                if action.get('after') == 'closing' and action.get('time')]
    return min(previous, key=closing_seconds) if previous else None


def closing_timer(value, *, actual_start, monotonic_now):
    seconds = closing_seconds(value)
    if seconds is None or actual_start is None:
        return None
    return max(0, seconds - max(0, monotonic_now - actual_start))


def clip_for_timed_close(block, *, actual_start, monotonic_now, active_kind, fired):
    """Plan de cierre del prototipo; no opera reproductores.

    Las acciones del mismo instante van juntas, en el orden configurado.
    El llamante conserva los índices ejecutados para no duplicar tonos.
    """
    if actual_start is None:
        return False, []
    due = []
    for index, action in enumerate(block.get('actions', ())):
        if index in fired or action.get('after') != 'closing' or not action.get('time'):
            continue
        if closing_timer(action['time'], actual_start=actual_start, monotonic_now=monotonic_now) == 0:
            due.append((closing_seconds(action['time']), index, action))
    if not due:
        return False, []
    due.sort()
    return active_kind in ('cuña', 'relleno'), [(index, action) for _, index, action in due]


def filler_date_matches(dates, now):
    """Fechas AAAA-MM-DD exactas o MM-DD que se repiten cada año; vacío vale todos los días."""
    values = [d for d in dates if d]
    if not values:
        return True
    return now.date().isoformat() in values or now.strftime('%m-%d') in values


def filler_applies(profile, now, block=None):
    """Un relleno vale si coinciden fecha, franja de día y hora, y bloque.

    Sin fechas vale todos los días; sin franjas, todo el día; sin bloques, todos."""
    blocks = [b for b in profile.get('blocks', ()) if b]
    if blocks and block not in blocks:
        return False
    if not filler_date_matches(profile.get('dates', ()), now):
        return False
    windows = profile.get('windows', ())
    if not windows:
        return True
    return any(inside(now,w['days'],w['start'],w['end']) for w in windows)


def filler_folders(profiles, now, block=None, general=()):
    """Carpetas de los rellenos específicos que valgan ahora para este bloque.

    Si ninguno vale, las carpetas del relleno general que el usuario eligió; si no
    hay, ninguna (silencio). Nunca se usa otra música."""
    specific = list(dict.fromkeys(folder for profile in profiles
        if filler_applies(profile, now, block)
        for folder in profile.get('folders', ()) if folder))
    if specific:
        return specific
    return list(dict.fromkeys(folder for folder in general if folder))


def choose_filler(profiles, now, *, block=None, general=(), actual_start, monotonic_now, close_at,
                  spots_remaining, spots_completed, spot_playing=False, position_actions_pending=False,
                  previous=None, list_tracks=None, choose=None):
    """Simulación: relleno solo si hay hueco hasta un cierre programado."""
    time_left = closing_timer(close_at, actual_start=actual_start, monotonic_now=monotonic_now)
    if not spots_completed or spots_remaining or spot_playing or position_actions_pending or not time_left:
        return None
    if list_tracks is None:
        from presentador import list_audio as list_tracks
    if choose is None:
        from random import choice as choose
    files = list(dict.fromkeys(track for folder in filler_folders(profiles, now, block, general)
                              for track in list_tracks(folder)))
    if not files:
        return None
    alternatives = [track for track in files if track != previous]
    return choose(alternatives or files), time_left


def preview_hidden_playlist(playlist, block, spots, now):
    """La vista previa sólo devuelve el orden interno. No escribe en la lista."""
    steps, unresolved = preview(block, spots, now)
    return {'visible_playlist': tuple(playlist), 'publicidad': steps, 'unresolved': unresolved}


def missed_immediate_pass(event, now, monotonic_now):
    """No catch-up for an immediate pass outside its scheduled civil second.

    A boundary handoff that actually started on time may finish its configured
    fade, but a queued or blocked pass never acquires that allowance.
    """
    scheduled = event.get('_publicidad_scheduled_at')
    if not event.get('_publicidad') or not event.get('immediate') or scheduled is None:
        return False
    if now.replace(microsecond=0) == scheduled:
        return False
    fade_until = event.get('_publicidad_ontime_fade_until')
    if event.get('_immediate_faded') and isinstance(fade_until,(float,int)) and monotonic_now <= fade_until:
        return False
    return True


def hidden_event(schedule, block_file):
    """Descriptor del Planificador; no inserta ni reemplaza la playlist."""
    weekdays = schedule['days']
    if isinstance(weekdays, str):
        weekdays = [int(value)-1 for value in weekdays.split(',')]
    return {'name': schedule['name'], 'action': 'Reproducir Archivo de Audio...',
            'param': block_file, 'kind': 'Normal', 'm3u_principal': False,
            'schedules': [{'days': weekdays, 'time': schedule['time']}],
            'immediate': bool(schedule.get('immediate')),
            'wait_minutes': 0 if schedule.get('immediate') else int(schedule.get('wait_minutes',0)),
            'wait_seconds': 0 if schedule.get('immediate') else int(schedule.get('wait_seconds',0))}


def eligible_schedules(schedules, scheduled_at, exclusions):
    """Una exclusión descarta el pase antes de convertirlo en evento pendiente."""
    from datetime import time
    if excluded(scheduled_at, exclusions) or publicidad_minute_excluded(scheduled_at, exclusions):
        return []
    return [row for row in schedules if time.fromisoformat(row['time']) == scheduled_at.time()
            and scheduled_at.weekday() in (tuple(int(d)-1 for d in row['days'].split(','))
                                          if isinstance(row['days'],str) else row['days'])]


def wait_expired(schedule, elapsed):
    """Simula el vencimiento del Planificador, sin retener antes del plazo."""
    if schedule.get('immediate'):
        return False
    seconds = int(schedule.get('wait_minutes',0))*60 + int(schedule.get('wait_seconds',0))
    return seconds > 0 and elapsed >= seconds


PLAY_ADVERTISING = 'Reproducir publicidad'


def first_pending_publicidad(events, *, now, exclusions, expired):
    """Select an eligible queued ad block, without consuming or building it."""
    if excluded(now, exclusions):
        return None
    eligible = ((ev.get('_queued_at', float('inf')), index, ev)
                for index, ev in enumerate(events)
                if ev.get('_publicidad') and not ev.get('disabled', False) and not expired(ev)
                and not publicidad_minute_excluded(ev.get('_publicidad_scheduled_at'), exclusions))
    chosen = min(eligible, key=lambda row: row[:2], default=None)
    return None if chosen is None else chosen[2]


def detector_ad_request(action, pending_blocks, *, hourly_voice, now, exclusions, elapsed=lambda block: 0):
    """Simula solo el ruteo del detector, no toca colas ni la retransmisión."""
    if action != PLAY_ADVERTISING:
        return 'otra acción', None
    if excluded(now, exclusions):
        return 'publicidad excluida', None
    pending_blocks = [block for block in pending_blocks if not wait_expired(block, elapsed(block))
                      and not publicidad_minute_excluded(block.get('_publicidad_scheduled_at'), exclusions)]
    if not pending_blocks:
        return 'sin bloque de publicidad pendiente', None
    if hourly_voice:
        return 'locución horaria en curso', None
    return 'bloque de publicidad pendiente', pending_blocks[0]


def filler_handoff(state, profiles, now, *, block=None, general=(), monotonic_now, active_kind=None, natural_end=False,
                   list_tracks=None, choose=None):
    """Siguiente paso del relleno después de la última cuña; no reproduce audio.

    Conserva el inicio y el límite del bloque aunque acabe una canción de
    relleno. Al coincidir el fin natural con el límite, gana el cierre.
    """
    if state.get('closed') or state.get('actual_start') is None:
        return ('none', None)
    left = closing_timer(state['close_at'], actual_start=state['actual_start'], monotonic_now=monotonic_now)
    if left is None:
        return ('none', None)
    if left == 0:
        state['closed'] = True
        return ('close', {'cut_filler': active_kind == 'relleno' and not natural_end})
    if active_kind == 'relleno' and not natural_end:
        return ('continue', left)
    candidate = choose_filler(profiles, now, block=block, general=general, actual_start=state['actual_start'], monotonic_now=monotonic_now,
                              close_at=state['close_at'], spots_remaining=state.get('spots_remaining',False),
                              spots_completed=state.get('spots_completed',0), spot_playing=active_kind=='cuña',
                              position_actions_pending=state.get('position_actions_pending',False),
                              previous=state.get('last_filler'), list_tracks=list_tracks, choose=choose)
    if candidate is None:
        return ('wait', left)
    state['last_filler'] = candidate[0]
    return ('play', candidate)


def jingle_placement(entries, *, positions, actions):
    """Build an editable placement map; reject missing anchors without moving audio."""
    placed, invalid = {}, []
    for item in entries:
        anchor = item.get('anchor')
        ref = item.get('target')
        if (anchor in ('before-position','after-position') and ref in positions or
            anchor in ('before-tone','after-tone') and ref in actions or
            anchor in ('after-last-spot','opening')) and (item.get('file') or item.get('folders')):
            placed.setdefault((anchor,ref),[]).append(item)
        else:
            invalid.append(item)
    return placed, invalid


def choose_jingle(entry, *, list_tracks=None, choose=None):
    path = entry.get('file')
    if path:
        return path if os.path.isfile(path) else None
    if list_tracks is None:
        from presentador import list_audio as list_tracks
    if choose is None:
        from random import choice as choose
    available = list(dict.fromkeys(track for folder in entry.get('folders', ()) for track in list_tracks(folder)))
    return choose(available) if available else None


def timed_closing_handoff(*, remaining, fade_seconds, fade_policy, hourly_active):
    """Simula ambas políticas de fundido; el editor no selecciona una por su cuenta."""
    if fade_policy not in ('end_at_zero', 'start_at_zero'):
        raise ValueError('Hace falta confirmar cómo se sincroniza el fundido con el cierre')
    start_fade_at = fade_seconds if fade_policy == 'end_at_zero' else 0.0
    tone_at = 0.0 if fade_policy == 'end_at_zero' else -fade_seconds
    return dict(fade=remaining <= start_fade_at, tone=remaining <= tone_at and not hourly_active,
                held_by_hourly=remaining <= tone_at and hourly_active)


DAY_NAMES = ('lunes', 'martes', 'miércoles', 'jueves', 'viernes', 'sábado', 'domingo')


def filler_sync(times, profiles, general=()):
    """Para cada horario de publicidad y cada día, qué relleno estaría activo a su hora.

    Solo lectura sobre el borrador: no abre la emisión ni toca la playlist."""
    from datetime import datetime
    reference_monday = date(2026, 1, 5)
    rows = []
    # This is a weekly preview: date-only rules keep their note, but their
    # dates do not filter out rows from the representative week.
    undated = [(p, dict(p, dates=())) for p in profiles]
    for row in times:
        try:
            at = time.fromisoformat(row['time'])
            days = sorted({int(x) for x in str(row['days']).split(',') if x.strip()})
        except (KeyError, ValueError):
            rows.append(f"{row.get('name', '')}: horario no válido")
            continue
        for number in days:
            if not 1 <= number <= 7:
                continue
            when = datetime.combine(reference_monday.replace(day=reference_monday.day + number - 1), at)
            active = [p for p, weekly in undated if filler_applies(weekly, when, row.get('name'))]
            names = [p.get('name', '') + (' [solo fechas: ' + ', '.join(p['dates']) + ']' if p.get('dates') else '')
                     for p in active]
            folders = dict.fromkeys(folder for p in active for folder in p.get('folders', ()) if folder)
            if names:
                tail = 'relleno ' + ', '.join(names) + ' (' + ' | '.join(folders) + ')'
            elif general:
                tail = 'relleno general (' + ' | '.join(general) + ')'
            else:
                tail = 'sin relleno activo'
            rows.append(f"{row.get('name', '')}, {DAY_NAMES[number - 1]} {at.isoformat()}: {tail}")
    return rows
