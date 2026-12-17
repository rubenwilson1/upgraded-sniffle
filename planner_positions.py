"""Ordering helpers for the isolated planner position trial.

A cohort belongs to one exact scheduled second. Runtime ranks are computed
once from the whole cohort before anything starts playing.
"""
from collections import defaultdict
from datetime import date, datetime, time, timedelta


def exact_time(value):
    if not isinstance(value, str) or len(value) not in (5, 8) or value[2] != ':' or (len(value) == 8 and value[5] != ':'):
        return None
    try:
        return time.fromisoformat(value).isoformat()
    except ValueError:
        return None


def participates(event):
    return (event.get('kind', 'Normal') == 'Normal'
            and not (event.get('immediate') or event.get('disabled')
                     or event.get('_publicidad') or event.get('_informativo')))


def rules_at(event, stamp):
    """Same precedence as the scheduler: explicit dates replace weekdays."""
    schedules = event.get('schedules')
    if schedules is None:
        schedules = [{'time': value, 'days': event.get('days', range(7))}
                     for value in event.get('times', [event.get('time', '')])]
    dates = event.get('emission_dates')
    second = stamp.strftime('%H:%M:%S')
    return [rule for rule in schedules if exact_time(rule.get('time')) == second and
            (stamp.date().isoformat() in dates if dates else stamp.weekday() in rule.get('days', ()))]


def reservations(rules):
    return {rule['planner_position'] for rule in rules
            if type(rule.get('planner_position')) is int and rule['planner_position'] > 0}


def reservation_context(others, sibling_rules, second, weekdays, dates):
    """Return occupied slots if all selected passes have the same peers.

    Weekly rules have seven normal cases plus all named date exceptions.
    Overlapping rules of this same event are deliberately left uneditable.
    """
    if exact_time(second) is None:
        return None
    others = [ev for ev in others if participates(ev)]
    def valid_dates(values):
        for value in values or ():
            try:
                parsed = date.fromisoformat(value)
            except (TypeError, ValueError):
                continue
            if parsed.isoformat() == value:
                yield parsed

    if dates:
        cases = set(valid_dates(dates))
    else:
        exceptions = {day for ev in others for day in valid_dates(ev.get('emission_dates'))}
        cases = {day for day in exceptions if day.weekday() in weekdays}
        for weekday in weekdays:
            day = date(2000, 1, 3) + timedelta(days=weekday)
            while day in exceptions:
                day += timedelta(days=7)
            cases.add(day)
    local = {'schedules': sibling_rules, 'emission_dates': dates}
    uniform = None
    for day in sorted(cases):
        stamp = datetime.combine(day, time.fromisoformat(second))
        if rules_at(local, stamp):
            return None
        group = []
        taken = set()
        for idx, event in enumerate(others):
            matched = rules_at(event, stamp)
            if not matched:
                continue
            slots = reservations(matched)
            if len(slots) > 1 or taken.intersection(slots):
                return None
            taken.update(slots)
            group.append((idx, next(iter(slots), None)))
        group = tuple(group)
        if not group or (uniform is not None and uniform != group):
            return None
        uniform = group
    return uniform


def first_free(requested, occupied):
    """Search only forwards. The next slot is created if needed."""
    if type(requested) is not int or requested < 1:
        raise ValueError('Posición no válida')
    taken = set(occupied)
    while requested in taken:
        requested += 1
    return requested


def rank_due(events_with_stamps, order_by_priority, priority_for=None):
    """Propose immutable ranks for enabled Normal events in this set of due events.

    The caller supplies the resolved original due second for each event, not
    the second at which a stalled GUI woke up. Returns a map by event index.
    Conflicting reservations from later edits fall back to existing order.
    """
    groups = defaultdict(list)
    for index, (event, stamp) in enumerate(events_with_stamps):
        if stamp is not None and participates(event):
            groups[stamp].append((index, event))
    result = {}
    for stamp, rows in groups.items():
        if len(rows) < 2:
            continue
        legacy_order = order_by_priority([event for _, event in rows])
        reserved = {}
        for index, event in rows:
            slots = reservations(rules_at(event, stamp))
            if len(slots) > 1 or reserved.keys() & slots:
                break  # Ambiguous dynamic overlap: do not silently reassign it.
            if slots:
                reserved[next(iter(slots))] = index
        else:
            if not reserved:
                continue
            indexes = {id(event): index for index, event in rows}
            slotted = set(reserved.values())
            slot = 1
            for event in legacy_order:
                index = indexes[id(event)]
                if index not in slotted:
                    slot = first_free(slot, reserved)
                    reserved[slot] = index
            for rank, position in enumerate(sorted(reserved)):
                result[reserved[position]] = ((stamp, rank) if priority_for is None else
                                              (stamp, rank, priority_for(legacy_order[rank])))
    return result


def apply_frozen_ranks(ordered, ranks):
    """Keep incoming legacy queue slots for every unrelated event/cohort.

    Only replace the members within their original cohort slots. Unlike
    recomputing reservations, this preserves their relative order after
    earlier members have already been dequeued.
    """
    items = list(ordered)
    by_stamp = defaultdict(list)
    for index, event in enumerate(items):
        stamped = ranks.get(id(event))
        if stamped is not None:
            stamp, rank = stamped[:2]
            by_stamp[stamp].append((index, rank, event))
    for members in by_stamp.values():
        for index, (_, _, event) in zip((item[0] for item in members), sorted(members, key=lambda item: item[1])):
            items[index] = event
    return items
