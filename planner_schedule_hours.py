"""Planner hour drafts. Disabled hours stay outside every executable list."""
from copy import deepcopy
from planner_positions import exact_time

INACTIVE_KEY='inactive_schedules'
INACTIVE_DRAFT='_editor_inactive'


def edit_hours(event, legacy):
    """Merge active and inactive passes for display without changing the event."""
    rows=[]
    for active,items in ((True,event.get('schedules',legacy)),(False,event.get(INACTIVE_KEY,()))):
        if not isinstance(items,(tuple,list)):
            continue
        for saved in items:
            if not isinstance(saved,dict):
                continue
            row=deepcopy(saved)
            if normalized:=exact_time(row.get('time')):
                row['time']=normalized
            if active:
                row.pop(INACTIVE_DRAFT,None)
            else:
                row[INACTIVE_DRAFT]=True
            rows.append(row)
    return sorted(rows,key=lambda row:row.get('time',''))


def active(rule):
    return not rule.get(INACTIVE_DRAFT,False)


def saved_hours(rules):
    """Older builds still read schedules/times/time, so all three omit disabled hours."""
    on,off=[],[]
    for row in rules:
        item=deepcopy(row)
        inactive=item.pop(INACTIVE_DRAFT,False)
        (off if inactive else on).append(item)
    times=sorted({row['time'] for row in on})
    data=dict(schedules=on,times=times,time=times[0] if times else '',
              days=sorted({day for row in on for day in row.get('days',())}))
    if off:
        data[INACTIVE_KEY]=off
    return data
