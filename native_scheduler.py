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
    """La regla original, tal cual aparece en el bucle de la app."""
    return [
        ev for ev in events
        if not ev.get("disabled", False) and any(
            any(stamp.strftime("%H:%M:%S") == (rule["time"] + ":00" if len(rule["time"]) == 5 else rule["time"])
                and (stamp.date().isoformat() in ev["emission_dates"] if ev.get("emission_dates") else stamp.weekday() in rule["days"])
                for rule in ev.get("schedules", [{"time": v, "days": ev.get("days", range(7))} for v in ev.get("times", [ev.get("time", "")])]))
            for stamp in (due_seconds if ev.get("immediate") else [second_key]))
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


def due_events(events, second_key, previous_second=None):
    """Eventos que vencen, en el orden de la lista, con la regla exacta de
    siempre. second_key y previous_second son datetime; previous_second puede
    ser None (primer latido)."""
    due_seconds = _due_seconds(second_key, previous_second)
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
