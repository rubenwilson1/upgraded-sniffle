"""Read-only preparation for an optional notice over the end of a song."""
import datetime as dt
import os
import tempfile

import presentador
import publicidad
from programme_exclusions import excluded, publicidad_minute_excluded
from scheduled_audio_prep import ScheduledAudioPrep, safe_local_audio


def available_spot(config, now, scheduled):
    """Eligibility check only. Leave each actual pick and rotation to Publicidad."""
    for spot in config.get('spots', ()):
        try:
            if not publicidad.eligible(spot, now, scheduled_at=scheduled):
                continue
            path = spot.get('path')
            if (presentador.list_audio(path) if spot.get('kind') == 'folder' else path and os.path.isfile(path)):
                return True
        except (ValueError, KeyError, TypeError, OSError):
            continue
    return False


def final_scheduled_break(config, slot, now, scheduled):
    """Only the last configured, non-excluded pass of this shift can say farewell."""
    if scheduled is None or slot is None:
        return False
    remaining = presentador.schedule_remaining({"schedules": [slot]}, now.weekday(), now.hour*60+now.minute)
    if remaining is None or remaining > 60:
        return False
    end = now.replace(second=0, microsecond=0) + dt.timedelta(minutes=remaining)
    exclusions = config.get('block', {}).get('exclusions', {})
    day = now.date()
    while day <= end.date():
        for row in config.get('times', ()):
            try:
                weekday = row['days']
                weekday = tuple(int(d)-1 for d in (weekday.split(',') if isinstance(weekday, str) else weekday))
                candidate = dt.datetime.combine(day, dt.time.fromisoformat(row['time']), tzinfo=now.tzinfo)
            except (ValueError, TypeError, KeyError):
                continue
            if (candidate.weekday() in weekday and max(scheduled, now) < candidate < end
                    and not excluded(candidate, exclusions)
                    and not publicidad_minute_excluded(candidate, exclusions) and available_spot(config, candidate, candidate)):
                return False
        day += dt.timedelta(days=1)
    return True


def prepare(rule, slot, config, now, scheduled, state):
    """Return detached PCM. Never keep a temporary WAV or claim the next rotation."""
    if not available_spot(config, now, scheduled):
        return None, 'no hay cuñas aptas'
    kind = 'farewell' if final_scheduled_break(config, slot, now, scheduled) else 'pause_call'
    weekday, minutes = now.weekday(), now.hour*60+now.minute
    key = f"{rule.get('name', '')}:{kind}"
    voice = presentador.pick_rule_voice(rule, kind, state, key, weekday, minutes, slot=slot)
    if not voice and kind == 'farewell':
        kind = 'pause_call'
        key = f"{rule.get('name', '')}:{kind}"
        voice = presentador.pick_rule_voice(rule, kind, state, key, weekday, minutes, slot=slot)
    if not safe_local_audio(voice, allow_mp3=True):
        return None, 'sin locución local preparada'
    bg = presentador.pick_rule_background(rule, kind, state, key+':fondo', weekday, minutes, slot=slot)
    if bg and not safe_local_audio(bg, allow_mp3=True):
        return None, 'fondo no disponible para preparar'
    prepared = ScheduledAudioPrep._load(voice)
    if prepared is None:
        return None, 'no se pudo preparar el audio con antelación'
    if bg:
        with tempfile.TemporaryDirectory(prefix='srb-ad-notice-') as directory:
            mix_path = os.path.join(directory, 'aviso.wav')
            if not presentador.render_with_background(voice, bg, mix_path):
                return None, 'no se pudo preparar el fondo'
            prepared = ScheduledAudioPrep._load(mix_path)
    if prepared is None:
        return None, 'no se pudo preparar el audio con antelación'
    payload = prepared[2]
    pcm, rate = payload
    section = presentador.effective_section(rule, kind, slot)
    clip = dict(path=voice, background=bg, level=int(section.get('level', 30)), down_ms=section.get('down_ms'),
                up_ms=section.get('up_ms'), prepared_notice=(voice, payload),
                pause_clock_label='despedida antes del bloque' if kind == 'farewell' else 'aviso antes del bloque')
    choices = {field: {k: v for k, v in state[field].items() if k in (key, key+':fondo')}
               for field in ('last', 'index')}
    return (clip, len(pcm)/rate, choices), None
