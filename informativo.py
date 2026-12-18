"""Traslado explícito y reversible de un evento del Planificador."""
from copy import deepcopy
from datetime import time
import re
import uuid

ACTIONS = {"Reproducir Archivo de Audio...", "Reproducir podcast (RSS)"}
DAYS = ('Lunes', 'Martes', 'Miércoles', 'Jueves', 'Viernes', 'Sábado', 'Domingo')


def slots(event):
    return event.get('schedules', [{'time': time, 'days': event.get('days', list(range(7)))}
                                  for time in event.get('times', [event.get('time','')])])


def normalized_slots(event):
    """Conserva la hora y los días, nunca la posición del Planificador."""
    return [{'time': time.fromisoformat(row['time']).isoformat(),
             'days': sorted({d for d in row.get('days', ()) if type(d) is int and 0 <= d < 7})}
            for row in slots(event)]


def playable(event):
    return (event.get('action') in ACTIONS and event.get('kind') != 'Superpuesto'
            and bool(event.get('param')) and not event.get('m3u_principal') and not event.get('block'))


def reason(event):
    if event.get('disabled') or event.get('_informativo_transfer'):
        return 'El evento ya está desactivado o trasladado.'
    if (event.get('action') not in ACTIONS or event.get('kind') == 'Superpuesto' or
            event.get('m3u_principal') or event.get('block')):
        return 'Esta acción o sus opciones no se pueden trasladar sin cambiar su funcionamiento.'
    if not event.get('param'):
        return 'Falta el archivo o la dirección del informativo.'
    times = slots(event)
    if not times or any(not isinstance(x, dict) or not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d)?', x.get('time','')) for x in times):
        return 'El evento no tiene pases válidos para trasladar.'
    return ''


def describe(event):
    source = str(event.get('param',''))
    # La vista previa no necesita revelar contraseñas ni consultas de URLs.
    source = re.sub(r'(?<=://)[^/\s@]+@', '…@', source).split('?')[0]
    dates = event.get('emission_dates')
    lines = [str(event.get('name','')), str(event.get('action','')), source]
    for row in slots(event):
        labels = dates or [DAYS[i] for i in row.get('days',[]) if type(i) is int and 0 <= i < 7]
        lines.append(f"{row.get('time','')}: " + ', '.join(labels))
    return '\n'.join(lines)


def staged_transfer(events, bulletins, selection, original):
    if not (0 <= selection < len(events) and events[selection] == original):
        raise ValueError('El evento cambió desde la vista previa. Elígelo otra vez.')
    why = reason(original)
    if why:
        raise ValueError(why)
    if any(same_event(existing, original) for existing in bulletins):
        raise ValueError("Ya existe este informativo en la nueva pestaña.")
    key = uuid.uuid4().hex
    candidate = deepcopy(original)
    candidate["m3u_principal"] = False
    candidate["schedules"] = normalized_slots(original)
    candidate['_informativo_transfer'] = key
    revised = deepcopy(events)
    revised[selection].update(disabled=True, _informativo_transfer=key)
    return revised, [*deepcopy(bulletins), candidate]


def restore_original(events, key):
    """Reactiva solo el original vinculado y desactivado por el traslado."""
    matches = [index for index, event in enumerate(events)
               if event.get('_informativo_transfer') == key and event.get('disabled')]
    if not key or len(matches) != 1:
        raise ValueError('El original ya no está desactivado o no se puede identificar. El traslado no se ha deshecho.')
    result = deepcopy(events)
    original = result[matches[0]]
    original.pop('_informativo_transfer', None)
    original['disabled'] = False
    return result


def same_event(a, b):
    def comparison(event):
        fields = {k: v for k, v in event.items() if not k.startswith('_') and k not in ('m3u_principal', 'schedules')}
        try:
            fields['schedules'] = normalized_slots(event)
        except (TypeError, ValueError, KeyError):
            fields['schedules'] = event.get('schedules')
        return fields
    return comparison(a) == comparison(b)


def eligible_at(events, second_key, stamps, exclusions):
    """Evalúa la exclusión en la hora programada, también al recuperar el reloj."""
    from programme_exclusions import excluded
    import native_scheduler
    valid_stamps = [stamp for stamp in stamps if not excluded(stamp, exclusions)]
    if not valid_stamps:
        return []
    eligible = [ev for ev in events if playable(ev)]
    return native_scheduler.due_events(eligible, second_key, stamps=valid_stamps)


def upcoming(engine, now, end):
    """Pases futuros para reservar la salida de playlist y precargar RSS."""
    from datetime import timedelta
    active = [ev for ev in getattr(engine, 'informativo_events', ()) if not ev.get('disabled') and playable(ev)]
    if not active or end <= now:
        return []
    # Generate rules' actual seconds instead of scanning every second of the horizon.
    start, finish = now.replace(microsecond=0), end.replace(microsecond=0)
    day = start.replace(hour=0, minute=0, second=0)
    stamps = set()
    while day <= finish:
        for ev in active:
            for rule in slots(ev):
                try:
                    at = time.fromisoformat(rule['time'])
                except (KeyError, TypeError, ValueError):
                    continue
                stamp = day.replace(hour=at.hour, minute=at.minute, second=at.second)
                if start < stamp <= finish:
                    stamps.add(stamp)
        day += timedelta(days=1)
    return eligible_at(active, finish, sorted(stamps), engine.informativo_exclusions)
