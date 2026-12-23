"""Independent wall-clock windows for the local broadcast recorder."""
import datetime as dt
import re

from recording_actions import action_rows, due_actions

SETTINGS_KEY = 'automatic_recording'
WEEKDAYS = ('Lunes', 'Martes', 'Miércoles', 'Jueves', 'Viernes', 'Sábado', 'Domingo')


def validated_row(row):
    if not isinstance(row, dict):
        raise ValueError('Franja inválida')
    name = str(row.get('name') or '').strip()
    start, end = row.get('start'), row.get('end')
    if not name or not all(isinstance(t, str) and re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d', t) for t in (start, end)):
        raise ValueError('Indica un nombre y horas válidas en formato HH:MM.')
    dated = any(key in row for key in ('start_date', 'end_date'))
    if dated:
        try:
            raw_dates = tuple(row.get(key) for key in ('start_date', 'end_date'))
            if not all(isinstance(date, str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}', date) for date in raw_dates):
                raise ValueError
            first, last = (dt.date.fromisoformat(date) for date in raw_dates)
        except ValueError:
            raise ValueError('Indica una fecha inicial y una fecha final válidas.') from None
        if (last, end) <= (first, start):
            raise ValueError('La fecha y hora finales tienen que ser posteriores al inicio.')
        return dict(name=name, start=start, end=end, days=[], dates=[], active=bool(row.get('active', True)),
                    start_date=first.isoformat(), end_date=last.isoformat())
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
        if 'start_date' in row:
            first = dt.date.fromisoformat(row['start_date'])
            last = dt.date.fromisoformat(row['end_date'])
            if (first, start) <= (day, when) < (last, end):
                active.add((first, row['start'], row['end'], last))
            continue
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
        self.action_owned = False
        self._seen_minutes = set()
        self._raw_actions = None
        self._rules = []
        self._raw = None
        self._settings = settings(None)

    def manual_stop(self):
        self.suppressed.update(self.active)
        self.owned = False
        self.action_owned = False

    def tick(self, now, data, recorder, start, stop, *, action_data=None, start_action=None):
        if data is not self._raw:
            self._raw = data
            self._settings = settings(data)
        cfg = self._settings
        self.active = occurrences(now, cfg['windows']) if cfg['enabled'] else set()
        # Avoid unbounded history while retaining a manual stop across clock jumps
        # and across reloads of the settings within this Broadcaster process.
        oldest = now.date() - dt.timedelta(days=1)
        self.suppressed = {key for key in self.suppressed if (key[3] if len(key) == 4 else key[0]) >= oldest}
        due = self.active - self.suppressed
        if action_data is not self._raw_actions:
            self._raw_actions = action_data
            self._rules = action_rows(action_data)
        # Evaluate a local wall-clock minute at most once. In particular, saving
        # a rule during a minute or repeating a minute after a clock rollback
        # does not start or stop a recording a second time.
        minute = (now.date(), now.hour, now.minute)
        pending = set()
        if minute not in self._seen_minutes:
            self._seen_minutes = {key for key in self._seen_minutes if key[0] >= oldest}
            self._seen_minutes.add(minute)
            if cfg['enabled']:
                pending = due_actions(now, self._rules)
        if not recorder.is_recording and (self.owned or self.action_owned):
            self.manual_stop()
            return
        if 'stop' in pending:
            # An explicit stop wins within this minute. It never takes ownership
            # of a recording started elsewhere, and never starts anything.
            if recorder.is_recording and (self.owned or self.action_owned):
                self.manual_stop()
                stop()
            elif not recorder.is_recording:
                self.suppressed.update(due)
            return
        if self.action_owned:
            if not cfg['enabled']:
                self.action_owned = False
                stop()
            return
        if not self.owned and 'start' in pending and not recorder.is_recording:
            self.action_owned = bool((start_action or start)())
            if not self.action_owned:
                self.suppressed.update(due)
            return
        if self.owned:
            if not due:
                self.owned = False
                stop()
        elif due and not recorder.is_recording:
            self.owned = bool(start())
            if not self.owned:
                self.suppressed.update(due)
