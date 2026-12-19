"""Vencimiento de eventos programados en C++ (scheduler.cpp); respaldo Python.

Reproduce exactamente la regla del bucle de eventos: un evento no
deshabilitado vence cuando alguna de sus reglas coincide en "HH:MM:SS" con
el instante y, si el evento tiene fechas de emisión, la fecha del instante
está entre ellas; si no, el weekday del instante está en los días de la
regla. Los eventos inmediatos comprueban toda la ventana de recuperación;
el resto solo el segundo actual."""
import ctypes
import datetime
import re

from native_mixer import _lib


class _Rule(ctypes.Structure):
    _fields_ = [("event_index", ctypes.c_int32), ("hour", ctypes.c_int32),
                ("minute", ctypes.c_int32), ("second", ctypes.c_int32),
                ("days_mask", ctypes.c_uint8)]


class _Date(ctypes.Structure):
    _fields_ = [("event_index", ctypes.c_int32), ("ymd", ctypes.c_int32)]


class _Stamp(ctypes.Structure):
    _fields_ = [("hour", ctypes.c_int32), ("minute", ctypes.c_int32),
                ("second", ctypes.c_int32), ("weekday", ctypes.c_int32),
                ("ymd", ctypes.c_int32)]


def _prepare():
    if _lib is None:
        return False
    try:
        _lib.srb_events_due.argtypes = [
            ctypes.POINTER(ctypes.c_uint8), ctypes.POINTER(ctypes.c_uint8),
            ctypes.POINTER(ctypes.c_uint8), ctypes.c_int32,
            ctypes.c_void_p, ctypes.c_int32,
            ctypes.c_void_p, ctypes.c_int32,
            ctypes.c_void_p, ctypes.c_int32,
            ctypes.POINTER(ctypes.c_int32), ctypes.c_int32]
        _lib.srb_events_due.restype = ctypes.c_int32
        _lib.srb_rules_match.argtypes = [
            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
            ctypes.c_int32,
            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
            ctypes.c_int32, ctypes.c_int32, ctypes.c_int32,
            ctypes.c_void_p, ctypes.c_int32]
        _lib.srb_rules_match.restype = ctypes.c_int32
        try:
            _lib.srb_events_order.argtypes = [
                ctypes.POINTER(ctypes.c_int32), ctypes.c_int32,
                ctypes.POINTER(ctypes.c_int32)]
            _lib.srb_events_order.restype = ctypes.c_int32
        except AttributeError:
            pass  # biblioteca sin la ordenación por prioridad: respaldo Python
        return True
    except AttributeError:
        return False


HAS_NATIVE = _prepare()

_TIME_RE = re.compile(r"^(\d\d):(\d\d)(?::(\d\d))?$")
_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")


def _due_seconds(second_key, previous_second):
    due = [second_key]
    if previous_second is not None:
        elapsed = int((second_key - previous_second).total_seconds())
        if 1 < elapsed <= 60:
            due = [previous_second + datetime.timedelta(seconds=n)
                   for n in range(1, elapsed + 1)]
    return due


def _due_events_py(events, second_key, due_seconds):
    """La regla del bucle de la app. Desde dic 2026 todos los eventos miran
    toda la ventana de recuperación (hasta 60 s): antes solo los inmediatos lo
    hacían y un evento normal atrapado en un tirón del hilo se perdía en
    silencio (el evento del receptor de las 00:00:01 del 17 dic 2026)."""
    return [
        ev for ev in events
        if not ev.get("disabled", False) and any(
            any(stamp.strftime("%H:%M:%S") == (rule["time"] + ":00" if len(rule["time"]) == 5 else rule["time"])
                and (stamp.date().isoformat() in ev["emission_dates"] if ev.get("emission_dates") else stamp.weekday() in rule["days"])
                for rule in ev.get("schedules", [{"time": v, "days": ev.get("days", range(7))} for v in ev.get("times", [ev.get("time", "")])]))
            for stamp in due_seconds)
    ]


def _flatten(events):
    disabled = (ctypes.c_uint8 * max(1, len(events)))()
    immediate = (ctypes.c_uint8 * max(1, len(events)))()
    has_dates = (ctypes.c_uint8 * max(1, len(events)))()
    rules, dates = [], []
    for i, ev in enumerate(events):
        if ev.get("disabled", False):
            disabled[i] = 1
        if ev.get("immediate"):
            immediate[i] = 1
        em_dates = ev.get("emission_dates")
        if em_dates:
            has_dates[i] = 1
            for d in em_dates:
                m = _DATE_RE.match(d) if isinstance(d, str) else None
                if m:
                    dates.append(_Date(i, int(m.group(1)) * 10000
                                       + int(m.group(2)) * 100 + int(m.group(3))))
        sched = ev.get("schedules", [{"time": v, "days": ev.get("days", range(7))}
                                     for v in ev.get("times", [ev.get("time", "")])])
        for rule in sched:
            t = rule.get("time", "")
            m = _TIME_RE.match(t) if isinstance(t, str) else None
            if not m:
                continue  # hora irreconocible: jamás coincide, como en el original
            mask = 0
            for day in rule.get("days", ()):
                if isinstance(day, int) and 0 <= day <= 6:
                    mask |= 1 << day
            rules.append(_Rule(i, int(m.group(1)), int(m.group(2)),
                               int(m.group(3)) if m.group(3) else 0, mask))
    return disabled, immediate, has_dates, rules, dates


def due_events(events, second_key, previous_second=None, *, stamps=None):
    """Eventos que vencen, en el orden de la lista, con la regla exacta de
    siempre. second_key y previous_second son datetime; previous_second puede
    ser None (primer latido). Stamps permite excluir segundos ya procesados
    al corregir el reloj; el último elemento ha de ser el segundo actual."""
    due_seconds = _due_seconds(second_key, previous_second) if stamps is None else stamps
    if not HAS_NATIVE or not events or not due_seconds:
        return _due_events_py(events, second_key, due_seconds)
    disabled, immediate, has_dates, rules, dates = _flatten(events)
    stamps = [_Stamp(st.hour, st.minute, st.second, st.weekday(),
                     st.year * 10000 + st.month * 100 + st.day)
              for st in due_seconds]
    rules_arr = (_Rule * len(rules))(*rules) if rules else None
    dates_arr = (_Date * len(dates))(*dates) if dates else None
    stamps_arr = (_Stamp * len(stamps))(*stamps)
    out = (ctypes.c_int32 * len(events))()
    rc = _lib.srb_events_due(
        disabled, immediate, has_dates, len(events),
        rules_arr, len(rules), dates_arr, len(dates),
        stamps_arr, len(stamps), out, len(events))
    if rc < 0:  # defensivo: ante cualquier inconsistencia, la regla de siempre
        return _due_events_py(events, second_key, due_seconds)
    return [events[out[i]] for i in range(rc)]


def _rules_match_py(rules, hour, minute, weekday, default_minutes):
    """La regla original, tal cual aparece en los bucles de toks y de hora."""
    return [
        rule for rule in rules
        if rule.get("enabled", True) and weekday in rule.get("days", []) and (
            [hour, minute] in rule["schedules"] if "schedules" in rule
            else hour in rule.get("hours", []) and minute in rule.get("minutes", default_minutes))
    ]


def _as_int(value):
    """int exacto si value es numérico entero (9, 9.0, True); None si no.
    Replica la igualdad de Python: 9 == 9.0 == True es 1, pero 9 != "9" y
    9 != 9.5."""
    if isinstance(value, (int, float)) and not isinstance(value, complex):
        try:
            as_int = int(value)
        except (OverflowError, ValueError):
            return None
        if value == as_int:
            return as_int
    return None


def rules_match(rules, hour, minute, weekday, default_minutes=(29, 59)):
    """Reglas de exclusión que coinciden con hour:minute en weekday.

    Misma regla de siempre: activadas, día en days, y par [h, m] en
    "schedules" si la regla lo trae; si no, h en hours y m en minutes
    (con el por defecto del sitio llamador)."""
    if not HAS_NATIVE or not rules:
        return _rules_match_py(rules, hour, minute, weekday, default_minutes)
    n = len(rules)
    enabled = (ctypes.c_uint8 * n)()
    days_mask = (ctypes.c_uint8 * n)()
    has_sched = (ctypes.c_uint8 * n)()
    sched_off = (ctypes.c_int32 * n)()
    sched_cnt = (ctypes.c_int32 * n)()
    hours_off = (ctypes.c_int32 * n)()
    hours_cnt = (ctypes.c_int32 * n)()
    mins_off = (ctypes.c_int32 * n)()
    mins_cnt = (ctypes.c_int32 * n)()
    sched_pairs, hours, mins = [], [], []
    for i, rule in enumerate(rules):
        if rule.get("enabled", True):
            enabled[i] = 1
        mask = 0
        for day in rule.get("days", ()):
            if isinstance(day, int) and 0 <= day <= 6:
                mask |= 1 << day
        days_mask[i] = mask
        if "schedules" in rule:
            has_sched[i] = 1
            sched_off[i] = len(sched_pairs) // 2
            count = 0
            for pair in rule.get("schedules") or ():
                if not isinstance(pair, (list, tuple)) or len(pair) < 2:
                    continue  # en el original jamás iguala a [h, m]
                h, m = _as_int(pair[0]), _as_int(pair[1])
                if h is None or m is None:
                    continue
                sched_pairs += [h, m]
                count += 1
            sched_cnt[i] = count
        else:
            hours_off[i] = len(hours)
            for v in rule.get("hours", ()):
                v = _as_int(v)
                if v is not None:
                    hours.append(v)
            hours_cnt[i] = len(hours) - hours_off[i]
            mins_off[i] = len(mins)
            for v in rule.get("minutes", default_minutes):
                v = _as_int(v)
                if v is not None:
                    mins.append(v)
            mins_cnt[i] = len(mins) - mins_off[i]
    sched_arr = (ctypes.c_int32 * len(sched_pairs))(*sched_pairs) if sched_pairs else (ctypes.c_int32 * 1)()
    hours_arr = (ctypes.c_int32 * len(hours))(*hours) if hours else (ctypes.c_int32 * 1)()
    mins_arr = (ctypes.c_int32 * len(mins))(*mins) if mins else (ctypes.c_int32 * 1)()
    out = (ctypes.c_int32 * n)()
    rc = _lib.srb_rules_match(
        enabled, days_mask, has_sched, sched_off, sched_cnt,
        hours_off, hours_cnt, mins_off, mins_cnt, n,
        sched_arr, hours_arr, mins_arr,
        int(hour), int(minute), int(weekday), out, n)
    if rc < 0:  # defensivo
        return _rules_match_py(rules, hour, minute, weekday, default_minutes)
    return [rules[out[i]] for i in range(rc)]


def rules_match_at(rules, stamp, default_minutes=(29,59)):
    """Use the scheduled date before asking the established minute matcher."""
    originals, selected = [], []
    iso = stamp.date().isoformat()
    weekday = stamp.weekday()
    for rule in rules:
        if rule.get('dates') or rule.get('annual_dates'):
            if iso not in rule.get('dates',()) and iso[5:] not in rule.get('annual_dates',()):
                continue
            timed = rule.get('schedules') if 'schedules' in rule else rule.get('hours')
            prepared = dict(rule,days=[weekday])
            if not timed:
                prepared['schedules'] = [[stamp.hour,stamp.minute]]
        else:
            prepared = rule
        originals.append(rule)
        selected.append(prepared)
    matched = {id(row) for row in rules_match(selected,stamp.hour,stamp.minute,weekday,default_minutes)}
    return [original for original,row in zip(originals,selected) if id(row) in matched]


PRIORITY_HIGH = "Alta"
PRIORITY_LOW = "Baja"


def event_priority(ev):
    """1 si el evento es de prioridad Alta; 0 (Baja) por defecto."""
    return 1 if str((ev or {}).get("priority", PRIORITY_LOW)).strip().lower() == "alta" else 0


def queued_event_priority(event):
    """Clock cohorts may exchange legacy slots, without changing saved priority."""
    rank = event.get('_planner_position_rank')
    return rank[2] if rank is not None else event_priority(event)


def order_by_priority(events):
    """Lista de eventos con los de prioridad Alta primero y, dentro de cada
    prioridad, en su orden original (ordenación estable en C++; respaldo Python)."""
    events = list(events)
    n = len(events)
    if n < 2:
        return events
    priorities = [event_priority(ev) for ev in events]
    if not any(priorities):
        return events
    if HAS_NATIVE and hasattr(_lib, "srb_events_order"):
        try:
            arr = (ctypes.c_int32 * n)(*priorities)
            out = (ctypes.c_int32 * n)()
            if _lib.srb_events_order(arr, n, out) == n:
                return [events[i] for i in out]
        except Exception:
            pass
    return ([e for e, p in zip(events, priorities) if p]
            + [e for e, p in zip(events, priorities) if not p])
