"""Independent wall-clock windows for the local broadcast recorder."""
import datetime as dt
import re

SETTINGS_KEY = 'automatic_recording'
WEEKDAYS = ('Lunes', 'Martes', 'Miércoles', 'Jueves', 'Viernes', 'Sábado', 'Domingo')


def validated_row(row):
    if not isinstance(row, dict):
        raise ValueError('Franja inválida')
    name = str(row.get('name') or '').strip()
    start, end = row.get('start'), row.get('end')
    if not name or not all(isinstance(t, str) and re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d', t) for t in (start, end)):
        raise ValueError('Indica un nombre y horas válidas en formato HH:MM.')
    if start == end:
        raise ValueError('Las horas de inicio y fin tienen que ser distintas.')
    days = row.get('days', [])
    dates = row.get('dates', [])
    if not isinstance(days, list) or any(type(day) is not int or not 0 <= day <= 6 for day in days):
        raise ValueError('Selecciona días de la semana válidos.')
    if (not isinstance(dates, list) or any(not isinstance(date, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', date) for date in dates)):
        raise ValueError('Escribe fechas completas en formato AAAA-MM-DD.')
    try:
        dates = sorted({dt.date.fromisoformat(date).isoformat() for date in dates})
    except ValueError:
        raise ValueError('Hay una fecha inválida. Usa AAAA-MM-DD.') from None
    if not days and not dates:
        raise ValueError('Marca algún día o añade al menos una fecha.')
    return dict(name=name, start=start, end=end, days=sorted(set(days)), dates=dates, active=bool(row.get('active', True)))


def settings(data):
    data = data if isinstance(data, dict) else {}
    source = data.get('windows')
    windows = []
    for row in source if isinstance(source, list) else ():
        try:
            windows.append(validated_row(row))
        except ValueError:
            continue
    return dict(enabled=data.get('enabled') is True, windows=windows)


def occurrences(now, windows):
    active = set()
    for row in windows:
        if not row['active']:
            continue
        start = dt.time.fromisoformat(row['start'])
        end = dt.time.fromisoformat(row['end'])
        when = now.time()
        day = now.date()
        if start < end:
            if not start <= when < end:
                continue
        elif when < end:
            day -= dt.timedelta(days=1)
        elif when < start:
            continue
        if day.weekday() in row['days'] or day.isoformat() in row['dates']:
            active.add((day, row['start'], row['end']))
    return active


class RecordingSchedule:
    def __init__(self):
        self.active = set()
        self.suppressed = set()
        self.owned = False
        self._raw = None
        self._settings = settings(None)

    def manual_stop(self):
        self.suppressed.update(self.active)
        self.owned = False

    def tick(self, now, data, recorder, start, stop):
        if data is not self._raw:
            self._raw = data
            self._settings = settings(data)
        cfg = self._settings
        self.active = occurrences(now, cfg['windows']) if cfg['enabled'] else set()
        # Avoid unbounded history while retaining a manual stop across clock jumps
        # and across reloads of the settings within this Broadcaster process.
        oldest = now.date() - dt.timedelta(days=1)
        self.suppressed = {key for key in self.suppressed if key[0] >= oldest}
        due = self.active - self.suppressed
        if self.owned:
            if not recorder.is_recording:
                self.manual_stop()
                return
            if not due:
                self.owned = False
                stop()
        elif due and not recorder.is_recording:
            self.owned = bool(start())
            if not self.owned:
                self.suppressed.update(due)
