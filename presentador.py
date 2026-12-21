"""Presentador automático: lógica pura (sin Qt) de reglas de locutor.

Cada locutor es una regla con nombre, horarios y la configuración de siete
apartados. En la v2 suenan todos: presentación de canciones y mensajes
interactivos al empezar una canción; intro de turno, aviso de pausa, vuelta de
la pausa y despedida por reloj.
"""
import copy
import json
from datetime import timedelta
import os
import random
import re
import tempfile

AUDIO_EXTENSIONS = (".mp3", ".wav", ".ogg", ".flac", ".aac", ".m4a", ".wma", ".opus", ".alac", ".aiff", ".aif")

MEDIA_EXCLUSIONS = (('Indicativo', 'No hablar sobre jingles o indicativos'),
                    ('Promo', 'No hablar sobre promos'))


def media_exclusions(raw=None):
    """Protege ambos contenidos por defecto. Un falso guardado se conserva."""
    raw = raw if isinstance(raw, dict) else {}
    return {kind: raw.get(kind, True) is not False for kind, _ in MEDIA_EXCLUSIONS}


DEFAULT_RULE = {
    "name": "",
    "enabled": True,
    "schedules": [],  # {"days": [0..6, lunes=0], "start": "HH:MM", "end": "HH:MM"}
    "songs": {
        "folder": "",       # locuciones en seco del locutor
        "own_folder": "",   # locuciones propias del usuario, con prioridad
        "level": 30,        # % que conserva la música mientras habla el locutor
        "exclude_music_events": True,  # clave histórica para mantener la casilla al volver a una versión anterior
        "every": 1,         # presenta una de cada N canciones (1 = todas)
        "down_ms": 1000,    # duración de la bajada de la música al hablar
        "up_ms": 2000,      # duración de la subida al terminar
    },
    "interactive": {"folder": "", "backgrounds": "", "every": 4, "random": True, "level": 30},
    "shift_intro": {"folder": "", "backgrounds": "", "random": True, "level": 30},
    "pause_call": {"minute": 0, "folder": "", "backgrounds": "", "level": 30},
    "pause_return": {"folder": "", "backgrounds": "", "level": 30},
    "farewell": {"folder": "", "backgrounds": "", "level": 30},
}


def new_rule(name=""):
    rule = copy.deepcopy(DEFAULT_RULE)
    rule["name"] = name
    return rule


def normalize_rule(raw):
    """Completa una regla cargada con los valores por defecto sin perder nada."""
    rule = new_rule(str(raw.get("name", "")) if isinstance(raw, dict) else "")
    if not isinstance(raw, dict):
        return rule
    rule["enabled"] = bool(raw.get("enabled", True))
    schedules = []
    for item in raw.get("schedules", []) or []:
        if not isinstance(item, dict):
            continue
        days = sorted({int(d) for d in item.get("days", []) if str(d).isdigit() and 0 <= int(d) <= 6})
        start, end = str(item.get("start", "")), str(item.get("end", ""))
        if parse_hhmm(start) is not None and parse_hhmm(end) is not None:
            entry = {"days": days, "start": start, "end": end}
            if item.get("profile") is not None:
                entry["profile"] = normalize_slot_profile(item.get("profile"))
            schedules.append(entry)
    rule["schedules"] = schedules
    for key, defaults in DEFAULT_RULE.items():
        if isinstance(defaults, dict) and isinstance(raw.get(key), dict):
            for field, default in defaults.items():
                value = raw[key].get(field, default)
                rule[key][field] = value
    for key in ("interactive", "shift_intro", "pause_call", "pause_return", "farewell"):
        rule[key]["slots"] = normalize_slots(raw[key].get("slots", []) if isinstance(raw.get(key), dict) else [])
    try:
        rule["songs"]["every"] = max(1, min(100, int(rule["songs"].get("every", 1))))
    except (TypeError, ValueError):
        rule["songs"]["every"] = 1
    for key in ("down_ms", "up_ms"):
        try:
            rule["songs"][key] = max(0, min(10000, int(rule["songs"].get(key, DEFAULT_RULE["songs"][key]))))
        except (TypeError, ValueError):
            rule["songs"][key] = DEFAULT_RULE["songs"][key]
    for key in ("songs", "interactive", "shift_intro", "pause_call", "pause_return", "farewell"):
        level = rule[key].get("level")
        if level is not None:
            try:
                rule[key]["level"] = max(0, min(100, int(level)))
            except (TypeError, ValueError):
                rule[key]["level"] = DEFAULT_RULE[key]["level"]
    rule["content_defaults"] = normalize_slot_profile(raw.get("content_defaults"))
    if raw.get("content_per_shift") is True:
        rule["content_per_shift"] = True
    if isinstance(raw.get("content_legacy_backup"), dict):
        rule["content_legacy_backup"] = copy.deepcopy(raw["content_legacy_backup"])
    return rule


MESSAGE_SECTIONS = ("interactive", "shift_intro", "pause_call", "pause_return", "farewell")

DEFAULT_SLOT_PROFILE = {"sections": {}, "music_folders": [], "music_shuffle": True}


SLOT_CONTROLS = {
    "songs": {"every": (1,100), "level": (0,100), "down_ms": (0,10000), "up_ms": (0,10000), "exclude_music_events": bool},
    "interactive": {"every": (1,100), "level": (0,100), "random": bool},
    "shift_intro": {"random": bool, "level": (0,100)},
    "pause_call": {"level": (0,100)}, "pause_return": {"level": (0,100)}, "farewell": {"level": (0,100)},
}


def effective_section(rule, kind, slot=None):
    settings = ((slot or {}).get("profile") or {}).get("controls", {}).get(kind, {})
    return {**rule.get(kind, {}), **settings}


def normalize_slot_profile(raw):
    """Perfil enlazado a una franja del locutor: carpetas propias por
    apartado de mensajes y carpetas de referencia para las canciones que ya
    eligió la lista. Nunca se usan para programar ni modificar la lista."""
    profile = {"sections": {}, "music_folders": [], "music_shuffle": True}
    if not isinstance(raw, dict):
        return profile
    sections = raw.get("sections", {})
    if isinstance(sections, dict):
        for kind in ("songs", *MESSAGE_SECTIONS):
            entry = sections.get(kind)
            if not isinstance(entry, dict):
                continue
            values = {}
            for field in ("folders", "backgrounds", "own_folders"):
                populated = entry.get(field)
                if isinstance(populated, list):
                    folders = list(dict.fromkeys(f.strip() for f in populated if isinstance(f, str) and f.strip()))
                    if folders:
                        values[field] = folders
            if entry.get("no_background") is True:
                values["no_background"] = True
            if values:
                profile["sections"][kind] = values
    music = []
    for f in raw.get("music_folders", []) or []:
        f = str(f).strip()
        if f and f not in music:
            music.append(f)
    profile["music_folders"] = music
    profile["music_shuffle"] = bool(raw.get("music_shuffle", True))
    if raw.get("compat_legacy") is True:
        profile["compat_legacy"] = True
    controls = {}
    raw_controls = raw.get("controls")
    if isinstance(raw_controls, dict):
        for kind, spec in SLOT_CONTROLS.items():
            entry = raw_controls.get(kind)
            if not isinstance(entry, dict):
                continue
            for field, bounds in spec.items():
                value = entry.get(field)
                if ((bounds is bool and type(value) is bool) or
                        (bounds is not bool and type(value) is int and bounds[0] <= value <= bounds[1])):
                    controls.setdefault(kind, {})[field] = value
    if controls:
        profile["controls"] = controls
    minute = raw.get("pause_call_minute")
    listed = raw.get("pause_call_minutes", [])
    minutes = sorted({value for value in listed if type(value) is int and 0 <= value <= 59}) if isinstance(listed, list) else []
    if minutes:
        profile["pause_call_minute"] = minute if minute in minutes and type(minute) is int else minutes[0]
        if len(minutes) > 1:
            profile["pause_call_minutes"] = minutes
    elif type(minute) is int and 0 <= minute <= 59:
        profile["pause_call_minute"] = minute
    if raw.get("pause_source") == "advertising":
        profile["pause_source"] = "advertising"
    backup = raw.get("compat_fallback")
    if isinstance(backup, dict):
        sections = normalize_slot_profile({"sections": backup})["sections"]
        if sections:
            profile["compat_fallback"] = sections
    return profile

DEFAULT_SLOT = {"days": [0, 1, 2, 3, 4, 5, 6], "start": "06:00", "end": "12:00", "folders": []}


def normalize_slot(raw):
    """Una franja con carpetas: días, inicio, fin y una o varias carpetas."""
    slot = dict(DEFAULT_SLOT, folders=[])
    if not isinstance(raw, dict):
        return slot
    days = sorted({int(d) for d in raw.get("days", []) if str(d).isdigit() and 0 <= int(d) <= 6})
    slot["days"] = days if days else list(DEFAULT_SLOT["days"])
    start, end = str(raw.get("start", "")), str(raw.get("end", ""))
    if parse_hhmm(start) is not None:
        slot["start"] = start
    if parse_hhmm(end) is not None:
        slot["end"] = end
    folders = []
    for f in raw.get("folders", []) or []:
        f = str(f).strip()
        if f and f not in folders:
            folders.append(f)
    slot["folders"] = folders
    return slot


def normalize_slots(raw_slots):
    return [normalize_slot(s) for s in raw_slots or [] if isinstance(s, dict)]


def parse_hhmm(text):
    match = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*", str(text))
    if not match:
        return None
    h, m = int(match.group(1)), int(match.group(2))
    if h > 23 or m > 59:
        return None
    return h * 60 + m


def schedule_active(rule, weekday, minutes):
    """True si el locutor está en horario. Una franja que cruza medianoche
    (22:00 a 02:00) cuenta los días de su inicio; la parte de madrugada
    pertenece al día siguiente."""
    for item in rule.get("schedules", []):
        start, end = parse_hhmm(item["start"]), parse_hhmm(item["end"])
        if end == 1439:  # "23:59" cubre hasta el final del día
            end = 1440
        if start is None or end is None:
            continue
        days = item.get("days", [])
        if start == end:
            continue
        if start < end:
            if weekday in days and start <= minutes < end:
                return True
        else:
            if weekday in days and minutes >= start:
                return True
            if (weekday - 1) % 7 in days and minutes < end:
                return True
    return False


def active_rules(rules, weekday, minutes):
    return [r for r in rules if r.get("enabled", True) and schedule_active(r, weekday, minutes)]


def presenter_shift_owner(rules, now, remembered=None):
    """El titular se mantiene hasta el fin de su franja, no por canción."""
    minutes = now.hour * 60 + now.minute
    candidates = []
    for rule in active_rules(rules, now.weekday(), minutes):
        for slot in rule["schedules"]:
            if not schedule_active({"schedules": [slot]}, now.weekday(), minutes):
                continue
            start = parse_hhmm(slot["start"])
            start_date = now.date() - timedelta(days=int(minutes < start))
            key = [rule["name"], start_date.isoformat(), slot["start"], slot["end"], sorted(slot["days"])]
            candidates.append((rule, slot, key))
    previous = [choice for choice in candidates if choice[2] == remembered]
    if len(previous) == 1:
        return previous[0]
    if candidates and all(choice[0] is candidates[0][0] for choice in candidates):
        return candidates[0]
    return None


def read_presenter_owner(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def save_presenter_owner(path, key):
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", delete=False,
                                     dir=os.path.dirname(os.path.abspath(path))) as f:
        temp_path = f.name
        try:
            json.dump(key, f)
        except BaseException:
            f.close()
            os.unlink(temp_path)
            raise
    try:
        os.replace(temp_path, path)
    finally:
        if os.path.exists(temp_path):
            os.unlink(temp_path)


def _find_in_folder(folder, stem):
    if not folder or not os.path.isdir(folder):
        return None
    wanted = stem.casefold()
    try:
        names = os.listdir(folder)
    except OSError:
        return None
    for name in sorted(names):
        base, ext = os.path.splitext(name)
        if ext.lower() in AUDIO_EXTENSIONS and base.casefold() == wanted:
            path = os.path.join(folder, name)
            if os.path.isfile(path):
                return path
    return None


def _is_copy(candidate, track_path):
    """Copia de la propia canción (mismo nombre de archivo y mismo tamaño)."""
    try:
        return (os.path.basename(candidate).casefold() == os.path.basename(track_path).casefold()
                and os.path.getsize(candidate) == os.path.getsize(track_path))
    except OSError:
        return False


def find_song_locution(rule, track_path, weekday=None, minutes=None, *, single_voice=False, slot=None):
    """Busca el mismo nombre, primero en locuciones propias y luego del locutor."""
    stem = os.path.splitext(os.path.basename(track_path))[0]
    songs = rule.get("songs", {})
    me = os.path.normcase(os.path.realpath(track_path))
    layers = content_layers(rule, "songs", weekday, minutes, slot=slot)
    sources = (("own_folders", "own_folder"),)
    if not single_voice:
        sources += (("folders", "folder"),)
    for field, legacy in sources:
        candidates = [entry.get(field, []) for entry in layers]
        if uses_original_folders(rule, weekday, minutes, slot=slot):
            candidates.append([songs.get(legacy, "")])
        for folders in candidates:
            for folder in folders:
                found = _find_in_folder(folder, stem)
                if found and os.path.normcase(os.path.realpath(found)) != me and not _is_copy(found, track_path):
                    return found
    return None


def matches_song_music_folders(track_path, slot):
    """Only the resolved audio already playing, never a playlist row or a title.

    Accept nested files, as the Principal random picker does, but do not
    confuse a differently located same-name file with the selected recording.
    """
    if not track_path or os.path.splitext(track_path)[1].lower() not in AUDIO_EXTENSIONS:
        return False
    if not os.path.isfile(track_path):
        return False
    track = os.path.normcase(os.path.realpath(track_path))
    for folder in ((slot or {}).get("profile") or {}).get("music_folders", []):
        if not folder or not os.path.isdir(folder):
            continue
        root = os.path.normcase(os.path.realpath(folder))
        try:
            if os.path.commonpath((root, track)) == root:
                return True
        except ValueError:
            continue  # Unidades Windows distintas.
    return False


def exclude_advertising(rule, slot=None):
    """The existing checkbox now applies to advertising, not ordinary music events."""
    return bool(effective_section(rule, "songs", slot).get("exclude_music_events", True))


def pick_song_presenter(rules, track_path, weekday, minutes, advertising_active=False, state=None, *, single_voice=False, slot=None):
    """Devuelve (regla, ruta de locución) del primer locutor activo que tenga
    locución para la canción, o None. Con state, cada locutor presenta solo una
    de cada N canciones con locución (songs.every; 1 = todas)."""
    eligible = active_rules(rules, weekday, minutes)
    if single_voice and len(eligible) != 1:
        return None
    for rule in eligible:
        if advertising_active and exclude_advertising(rule, slot):
            continue
        path = find_song_locution(rule, track_path, weekday, minutes, single_voice=single_voice, slot=slot)
        if path:
            if state is not None:
                every = max(1, int(effective_section(rule, "songs", slot).get("every", 1) or 1))
                counts = state.setdefault("song_count", {})
                n = counts.get(rule.get("name", ""), 0) + 1
                if n < every:
                    counts[rule.get("name", "")] = n
                    continue
                counts[rule.get("name", "")] = 0
            return rule, path
    return None


def schedule_remaining(rule, weekday, minutes):
    """Minutos que faltan para que termine la franja activa, o None."""
    best = None
    for item in rule.get("schedules", []):
        start, end = parse_hhmm(item["start"]), parse_hhmm(item["end"])
        if end == 1439:  # "23:59" cubre hasta el final del día
            end = 1440
        if start is None or end is None or start == end:
            continue
        days = item.get("days", [])
        left = None
        if start < end:
            if weekday in days and start <= minutes < end:
                left = end - minutes
        else:
            if weekday in days and minutes >= start:
                left = 1440 - minutes + end
            elif (weekday - 1) % 7 in days and minutes < end:
                left = end - minutes
        if left is not None and (best is None or left > best):
            best = left
    return best


def list_audio(folder):
    if not folder or not os.path.isdir(folder):
        return []
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return []
    return [os.path.join(folder, n) for n in names
            if os.path.splitext(n)[1].lower() in AUDIO_EXTENSIONS and os.path.isfile(os.path.join(folder, n))]


def slot_folders(section, weekday, minutes):
    """Carpetas de la franja activa del apartado, o None si el apartado no
    tiene franjas (se usa su carpeta de siempre). Lista vacía si hay franjas
    pero ninguna activa a esta hora."""
    slots = section.get("slots", []) or []
    if not slots:
        return None
    probe = {"schedules": []}
    for slot in slots:
        probe["schedules"] = [{"days": slot.get("days", []), "start": slot.get("start", ""), "end": slot.get("end", "")}]
        if schedule_active(probe, weekday, minutes):
            return [f for f in slot.get("folders", []) if f]
    return []


def pick_from_folders(folders, state, key, randomize=True, rng=None):
    """Elige un archivo del conjunto de carpetas (varias a la vez, sin
    repetir el último si hay más de uno) o en orden. None si ninguna tiene
    audio."""
    files = []
    for folder in folders or []:
        for path in list_audio(folder):
            if path not in files:
                files.append(path)
    files.sort()
    if not files:
        return None
    last = state.setdefault("last", {}).get(key)
    if randomize:
        options = [f for f in files if f != last] or files
        choice = (rng or random).choice(options)
    else:
        index = state.setdefault("index", {}).get(key, -1) + 1
        index %= len(files)
        state["index"][key] = index
        choice = files[index]
    state["last"][key] = choice
    return choice


def active_schedule_item(rule, weekday, minutes):
    """La franja horaria del locutor activa a esta hora, o None."""
    for item in rule.get("schedules", []) or []:
        probe = {"schedules": [item]}
        if schedule_active(probe, weekday, minutes):
            return item
    return None


def content_layers(rule, kind, weekday, minutes, *, slot=None):
    item = slot if slot is not None else (active_schedule_item(rule, weekday, minutes) if weekday is not None and minutes is not None else None)
    profile = (item or {}).get("profile") or {}
    fallback = (profile.get("compat_fallback", {}) if rule.get("content_per_shift")
                else (rule.get("content_defaults") or {}).get("sections", {}))
    return [profile.get("sections", {}).get(kind, {}), fallback.get(kind, {})]


def uses_original_folders(rule, weekday, minutes, *, slot=None):
    if "content_legacy_backup" in rule:
        return False
    if not rule.get("content_per_shift"):
        return True
    item = slot if slot is not None else (active_schedule_item(rule, weekday, minutes) if weekday is not None and minutes is not None else None)
    return bool(((item or {}).get("profile") or {}).get("compat_legacy"))


def _rule_voice_folders(rule, kind, weekday, minutes, slot):
    section = effective_section(rule, kind, slot)
    item = slot if slot is not None else (active_schedule_item(rule, weekday, minutes) if rule.get("content_per_shift") else None)
    legacy = not rule.get("content_per_shift") or bool(((item or {}).get("profile") or {}).get("compat_legacy"))
    active, default = content_layers(rule, kind, weekday, minutes, slot=slot)
    return (active.get("folders"),
            slot_folders(section, weekday, minutes) if legacy and weekday is not None and minutes is not None else None,
            default.get("folders"), [section.get("folder", "")] if uses_original_folders(rule, weekday, minutes, slot=slot) else [])


def pick_rule_voice(rule, kind, state, key, weekday, minutes, *, slot=None):
    """Perfil de franja, excepciones heredadas, contenido habitual, carpeta antigua."""
    randomize = effective_section(rule, kind, slot).get("random", True)
    for folders in _rule_voice_folders(rule, kind, weekday, minutes, slot):
        picked = pick_from_folders(folders, state, key, randomize)
        if picked:
            return picked
    return None


def pick_rule_background(rule, kind, state, key, weekday, minutes, *, slot=None):
    """El fondo se resuelve de forma independiente. Sin fondo detiene la herencia."""
    for entry in content_layers(rule, kind, weekday, minutes, slot=slot):
        if entry.get("no_background"):
            return None
        picked = pick_from_folders(entry.get("backgrounds"), state, key, True)
        if picked:
            return picked
    if uses_original_folders(rule, weekday, minutes, slot=slot):
        return pick_file(rule.get(kind, {}).get("backgrounds", ""), state, key, True)
    return None


def legacy_slots_for(rule, kind, schedule=None):
    """Excepciones conservadas y visibles aunque no coincidan exactamente con un turno."""
    slots = rule.get(kind, {}).get("slots", [])
    if schedule is None:
        return list(slots)
    window = coverage(schedule)
    return [slot for slot in slots if coverage(slot) & window]


def coverage(item):
    """Minutos de la semana que cubre la franja, incluyendo medianoche."""
    start, end = parse_hhmm(item.get("start")), parse_hhmm(item.get("end"))
    if end == 1439:
        end = 1440
    if start is None or end is None or start == end:
        return frozenset()
    duration = (end - start) % 1440
    if duration == 0:
        duration = 1440
    return frozenset((day * 1440 + start + n) % 10080
                     for day in item.get("days", []) for n in range(duration))


def migrate_content_editor(rule):
    """Migra una copia al abrir la edición; Cancelar no guarda ningún cambio."""
    rule = normalize_rule(copy.deepcopy(rule))
    if "content_legacy_backup" in rule:
        return rule
    keys = ("songs", *MESSAGE_SECTIONS)
    rule["content_legacy_backup"] = {kind: {f: copy.deepcopy(v) for f, v in rule[kind].items()
                                             if f in ("folder", "own_folder", "backgrounds", "slots")}
                                     for kind in keys}
    rule["content_legacy_backup"]["schedules"] = copy.deepcopy(rule["schedules"])
    base = rule["content_defaults"]["sections"]
    for kind in keys:
        old = rule[kind]
        for previous, new in (("folder", "folders"), ("own_folder", "own_folders"), ("backgrounds", "backgrounds")):
            path = old.get(previous)
            if path:
                base.setdefault(kind, {}).setdefault(new, [path])
    schedules = rule["schedules"]
    windows = [coverage(slot) for slot in schedules]
    for kind in MESSAGE_SECTIONS:
        slots = rule[kind]["slots"]
        old_windows = [coverage(slot) for slot in slots]
        remain = []
        for i, slot in enumerate(slots):
            window = old_windows[i]
            exact = [j for j, existing in enumerate(windows) if window and window == existing]
            if (len(exact) != 1 or not slot["folders"]
                    or any(other & window for j, other in enumerate(windows) if j != exact[0])
                    or any(other & window for k, other in enumerate(old_windows) if k != i)):
                remain.append(slot)
                continue
            shift = schedules[exact[0]]
            entry = shift.setdefault("profile", normalize_slot_profile(None))["sections"].setdefault(kind, {})
            if entry.get("folders"):
                # Son dos escalones de prioridad diferentes; no mezclar sus ficheros.
                remain.append(slot)
                continue
            entry["folders"] = list(slot["folders"])
        rule[kind]["slots"] = remain
    return rule

def migrate_content_per_shift(rule):
    """Traslada el respaldo a cada franja sin mezclar niveles de búsqueda.

    Se llama sobre la copia del editor. El antiguo contenido queda guardado
    para poder volver a una versión anterior, pero aquí ya no se consulta.
    """
    rule = normalize_rule(rule)
    if not rule.get("content_per_shift"):
        default = rule["content_defaults"]["sections"]
        old_folders = "content_legacy_backup" not in rule and any(
            rule[kind].get(field) for kind in ("songs", *MESSAGE_SECTIONS)
            for field in ("folder", "own_folder", "backgrounds"))
        old_slots = any(rule[kind].get("slots") for kind in MESSAGE_SECTIONS)
        if default or old_folders or old_slots:
            for item in rule["schedules"]:
                profile = item.setdefault("profile", normalize_slot_profile(None))
                if default:
                    profile["compat_fallback"] = copy.deepcopy(default)
                if old_folders or old_slots:
                    profile["compat_legacy"] = True
        rule["content_per_shift"] = True
    return rule


def pick_section_voice(section, state, key, weekday, minutes):
    """Voz de un apartado de mensajes: si el apartado tiene franjas con
    carpetas, se elige de las carpetas de la franja activa; si la franja no
    tiene audio (o no hay franja activa a esta hora), se usa la carpeta de
    siempre del apartado, para que nunca se quede sin decir nada. Sin
    franjas, la carpeta de siempre."""
    randomize = section.get("random", True)
    folders = slot_folders(section, weekday, minutes)
    if folders is not None:
        choice = pick_from_folders(folders, state, key, randomize)
        if choice:
            return choice
    return pick_file(section.get("folder", ""), state, key, randomize)


def pick_file(folder, state, key, randomize=True, rng=None):
    """Elige un archivo de la carpeta: al azar (sin repetir el último si hay más
    de uno) o en orden. None si la carpeta no tiene audio."""
    files = list_audio(folder)
    if not files:
        return None
    last = state.setdefault("last", {}).get(key)
    if randomize:
        options = [f for f in files if f != last] or files
        choice = (rng or random).choice(options)
    else:
        index = state.setdefault("index", {}).get(key, -1) + 1
        index %= len(files)
        state["index"][key] = index
        choice = files[index]
    state["last"][key] = choice
    return choice


def new_state():
    return {"was_active": {}, "fired": set(), "songs_since": {}, "last": {}, "index": {}}


def pause_call_schedule(rule, item):
    profile = (item or {}).get("profile") or {}
    minutes = profile.get("pause_call_minutes")
    if not minutes:
        minutes = [int(profile.get("pause_call_minute", rule.get("pause_call", {}).get("minute", 0)))]
    return tuple((minute, (minute - 2) % 60) for minute in minutes)


def parse_pause_call_minutes(text):
    parts = [part.strip() for part in text.split(",")]
    if any(not re.fullmatch(r"[0-9]{1,2}", part) or int(part) > 59 for part in parts):
        raise ValueError("Escribe uno o varios minutos de 0 a 59 separados por comas. Por ejemplo: 25, 55.")
    return sorted({int(part) for part in parts})


def pause_uses_advertising(item):
    return ((item or {}).get("profile") or {}).get("pause_source") == "advertising"


def clock_events(rules, now, state, *, single_voice=False, owner=None):
    """Eventos por reloj que tocan ahora: lista de (regla, tipo) con tipo
    'shift_intro', 'pause_call', 'pause_return' o 'farewell'. Cada uno se
    dispara una sola vez. La primera pasada solo toma nota de quién está en
    horario, para no saludar al arrancar la aplicación a mitad de turno."""
    weekday, minutes = now.weekday(), now.hour * 60 + now.minute
    day = now.strftime("%Y-%m-%d")
    first = not state["was_active"]
    events = []
    ambiguous = single_voice and owner is None and len(active_rules(rules, weekday, minutes)) > 1
    for rule in rules:
        name = rule.get("name", "")
        item = active_schedule_item(rule, weekday, minutes) if rule.get("enabled", True) else None
        if owner is not None and rule is owner[0]:
            item = owner[1]
        key_slot = None
        if item is not None:
            start = parse_hhmm(item["start"])
            date = now.date()
            if minutes < start:  # parte de madrugada de la misma franja
                date -= timedelta(days=1)
            key_slot = (date, item["start"], item["end"], tuple(item["days"]))
        was = state["was_active"].get(name)
        state["was_active"][name] = key_slot
        if not key_slot or ambiguous or (owner is not None and rule is not owner[0]):
            continue
        started_now = not first and key_slot != was and minutes == start
        if started_now:
            events.append((rule, "shift_intro"))
            state["fired"].add(f"shift:{name}:{day}:{minutes}")
        if pause_uses_advertising(item):
            # Intro de turno sigue ligada a la franja. Aviso y vuelta no se
            # duplican por reloj si el locutor los ha ligado a Publicidad.
            continue
        if now.minute in (0, 30):
            key = f"ret:{name}:{day}:{minutes}"
            if key not in state["fired"] and not started_now and f"shift:{name}:{day}:{minutes}" not in state["fired"]:
                state["fired"].add(key)
                events.append((rule, "pause_return"))
        call_minutes = {call_minute for _, call_minute in pause_call_schedule(rule, item)}
        if now.minute in call_minutes:
            key = f"call:{name}:{day}:{now.hour}:{now.minute}"
            if key not in state["fired"]:
                state["fired"].add(key)
                left = schedule_remaining({"schedules": [item]}, weekday, minutes)
                later_in_shift = left is not None and any(0 < (minute - now.minute) % 60 < left for minute in call_minutes)
                if left is not None and left <= 60 and not later_in_shift:
                    events.append((rule, "farewell"))
                else:
                    events.append((rule, "pause_call"))
    if len(state["fired"]) > 400:
        state["fired"] = {k for k in state["fired"] if day in k}
    return events


def song_interactive_due(rule, state, *, slot=None, weekday=None, minutes=None, consume=True):
    """Count a song; production confirms delivery separately from eligibility."""
    name = rule.get("name", "")
    every = max(1, int(effective_section(rule, "interactive", slot).get("every", 4)))
    count = min(every, state["songs_since"].get(name, 0) + 1)
    state["songs_since"][name] = count
    if count < every:
        return False
    if not any(list_audio(folder) for folders in _rule_voice_folders(rule, "interactive", weekday, minutes, slot)
               for folder in (folders or ())):
        return False
    if consume:
        state["songs_since"][name] = 0
    return True


def render_with_background(voice_path, background_path, out_path, background_gain=0.25, tail_seconds=1.5):
    """Mezcla la voz sobre un fondo musical y escribe un WAV. El fondo entra con
    un fundido corto, dura lo que la voz más una cola y sale con fundido. Si el
    fondo no se puede leer devuelve False y quien llama usa la voz sola."""
    import numpy as np
    import soundfile as sf
    try:
        voice, rate = sf.read(voice_path, dtype="float32", always_2d=True)
        if background_path:
            need = int(len(voice) + tail_seconds * rate)
            with sf.SoundFile(background_path) as bg_file:
                bg_rate = bg_file.samplerate
                frames = int(need * bg_rate / rate) + 1
                bg = bg_file.read(frames, dtype="float32", always_2d=True)
        else:
            return False
    except Exception:
        return False
    if not len(bg) or not len(voice):
        return False

    def stereo(a):
        if a.shape[1] == 1:
            return np.repeat(a, 2, axis=1)
        return a[:, :2]

    voice, bg = stereo(voice), stereo(bg)
    if bg_rate != rate:
        n = int(len(bg) * rate / bg_rate)
        x = np.linspace(0, len(bg) - 1, n)
        bg = np.stack([np.interp(x, np.arange(len(bg)), bg[:, ch]) for ch in (0, 1)], axis=1).astype(np.float32)
    total = int(len(voice) + tail_seconds * rate)
    bg = bg[:total]
    out = np.zeros((total, 2), dtype=np.float32)
    out[:len(bg)] += bg * background_gain
    fade_in, fade_out = min(len(bg), int(0.3 * rate)), min(len(bg), int(1.0 * rate))
    if fade_in:
        out[:fade_in] *= np.linspace(0, 1, fade_in, dtype=np.float32)[:, None]
    if fade_out:
        out[len(bg) - fade_out:len(bg)] *= np.linspace(1, 0, fade_out, dtype=np.float32)[:, None]
    out[:len(voice)] += voice
    np.clip(out, -1.0, 1.0, out=out)
    sf.write(out_path, out, rate, subtype="PCM_16", format="WAV")
    return True


ALL_DAY_SCHEDULE = {"days": [0, 1, 2, 3, 4, 5, 6], "start": "00:00", "end": "23:59"}


def migrate_autointro_rules(settings):
    """Los perfiles de AutoIntro sin clave de horarios (anteriores a los horarios)
    reciben una franja de todos los días 00:00-23:59 para seguir actuando igual.
    Un perfil con la lista de horarios vacía no actúa nunca. Devuelve cuántos
    perfiles migró."""
    migrated = 0
    for rule in settings.get("rules", []) or []:
        if isinstance(rule, dict) and "schedules" not in rule:
            rule["schedules"] = [dict(ALL_DAY_SCHEDULE, days=list(ALL_DAY_SCHEDULE["days"]))]
            migrated += 1
    return migrated


DEFAULT_AUTO_PISADOR = {
    "name": "",
    "enabled": True,
    "folder": "",
    "schedules": [],      # sin franjas no actúa nunca
    "every_minutes": 10,  # cada cuántos minutos suena uno
    "random": True,       # al azar (sin repetir el último) o en orden
    "volume": 100,        # % de volumen del pisador
    "music": 30,          # % que conserva la música mientras suena
}


def normalize_auto_pisador(raw):
    item = copy.deepcopy(DEFAULT_AUTO_PISADOR)
    if not isinstance(raw, dict):
        return item
    item["name"] = str(raw.get("name", ""))
    item["enabled"] = bool(raw.get("enabled", True))
    item["folder"] = str(raw.get("folder", ""))
    item["random"] = bool(raw.get("random", True))
    for key, low, high in (("every_minutes", 1, 240), ("volume", 0, 100), ("music", 0, 100)):
        try:
            item[key] = max(low, min(high, int(raw.get(key, item[key]))))
        except (TypeError, ValueError):
            pass
    schedules = []
    for s in raw.get("schedules", []) or []:
        if isinstance(s, dict) and parse_hhmm(s.get("start", "")) is not None and parse_hhmm(s.get("end", "")) is not None:
            days = sorted({int(d) for d in s.get("days", []) if str(d).isdigit() and 0 <= int(d) <= 6})
            schedules.append({"days": days, "start": str(s["start"]), "end": str(s["end"])})
    item["schedules"] = schedules
    return item


def auto_pisadores_due(profiles, now, state, now_ts):
    """Perfiles de pisadores automáticos que tocan ahora: activos, dentro de
    sus franjas (sin franjas nunca) y con al menos every_minutes desde el último
    (o desde que arrancó el reloj). Marca el momento al devolverlos."""
    last = state.setdefault("pisador_last", {})
    weekday, minutes = now.weekday(), now.hour * 60 + now.minute
    due = []
    for profile in profiles:
        name = profile.get("name", "")
        if not profile.get("enabled", True) or not schedule_active(profile, weekday, minutes):
            last.pop(name, None)  # al entrar en franja cuenta desde cero
            continue
        if name not in last:
            last[name] = now_ts
            continue
        if now_ts - last[name] >= max(1, int(profile.get("every_minutes", 10))) * 60:
            last[name] = now_ts
            due.append(profile)
    return due
