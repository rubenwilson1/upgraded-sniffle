"""Presentador automático: lógica pura (sin Qt) de reglas de locutor.

Cada locutor es una regla con nombre, horarios y la configuración de siete
apartados. En la v1 suenan Horarios y Presentación de canciones; los demás
apartados guardan su configuración y todavía no suenan.
"""
import copy
import os
import re

AUDIO_EXTENSIONS = (".mp3", ".wav", ".ogg", ".flac", ".aac", ".m4a", ".wma", ".opus", ".alac", ".aiff", ".aif")

DEFAULT_RULE = {
    "name": "",
    "enabled": True,
    "schedules": [],  # {"days": [0..6, lunes=0], "start": "HH:MM", "end": "HH:MM"}
    "songs": {
        "folder": "",       # locuciones en seco del locutor
        "own_folder": "",   # locuciones propias del usuario, con prioridad
        "level": 30,        # % que conserva la música mientras habla el locutor
        "exclude_music_events": True,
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
            schedules.append({"days": days, "start": start, "end": end})
    rule["schedules"] = schedules
    for key, defaults in DEFAULT_RULE.items():
        if isinstance(defaults, dict) and isinstance(raw.get(key), dict):
            for field, default in defaults.items():
                value = raw[key].get(field, default)
                rule[key][field] = value
    for key in ("songs", "interactive", "shift_intro", "pause_call", "pause_return", "farewell"):
        level = rule[key].get("level")
        if level is not None:
            try:
                rule[key]["level"] = max(0, min(100, int(level)))
            except (TypeError, ValueError):
                rule[key]["level"] = DEFAULT_RULE[key]["level"]
    return rule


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


def find_song_locution(rule, track_path):
    """Locución para la canción: primero la carpeta propia del usuario, luego
    la del locutor, por el mismo nombre de archivo (sin extensión)."""
    stem = os.path.splitext(os.path.basename(track_path))[0]
    songs = rule.get("songs", {})
    return _find_in_folder(songs.get("own_folder", ""), stem) or _find_in_folder(songs.get("folder", ""), stem)


def pick_song_presenter(rules, track_path, weekday, minutes, music_event_playing=False):
    """Devuelve (regla, ruta de locución) del primer locutor activo que tenga
    locución para la canción, o None."""
    for rule in active_rules(rules, weekday, minutes):
        if music_event_playing and rule.get("songs", {}).get("exclude_music_events", True):
            continue
        path = find_song_locution(rule, track_path)
        if path:
            return rule, path
    return None
