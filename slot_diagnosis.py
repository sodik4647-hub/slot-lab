"""Read-only explanation of a single requested wall start from the real grid."""

from __future__ import annotations

from datetime import date

from slot_data import (SlotError, _DayGrid, _clock, _date_rule, _get_zone, _merged_busy,
                       _wall_text, normalize_config, normalize_options, suggest)

MAX_NEAREST = 3


def diagnose(config,options):
    """Return one primary reason in fixed priority, and actual nearby offers."""
    required,optional = {'date','startTime','durationMinutes'}, {'stepMinutes'}
    if not isinstance(options,dict) or not required<=options.keys()<=required|optional:
        raise SlotError('Укажите дату, время начала и длительность; шаг необязателен.')
    query = normalize_options({'fromDate':options['date'],'durationMinutes':options['durationMinutes'],
                               **({'stepMinutes':options['stepMinutes']} if 'stepMinutes' in options else {})})
    minute = _clock(options['startTime'])
    duration,step = query['durationMinutes'],query['stepMinutes']
    workspace = normalize_config(config)
    day = date.fromisoformat(query['fromDate'])
    rule_name,rule = _date_rule(workspace,day)
    grid = _DayGrid(day,_get_zone(workspace['zone']),rule,_merged_busy(workspace))
    status,slot = grid.evaluate(minute,duration,step)
    nearest = []
    if status not in ('available','closed','dst_unavailable'):
        offers = suggest(workspace,query)['slots']
        nearest = sorted(offers,key=lambda row:(abs(_clock(row['startTime'])-minute),row['startTime']))[:MAX_NEAREST]
    nominal_end = minute+duration
    return {'zone':workspace['zone'],'date':day.isoformat(),'startTime':_wall_text(minute),
            'endTime':_wall_text(nominal_end) if nominal_end<=1440 else None,
            'durationMinutes':duration,'stepMinutes':step,'rule':rule_name,
            'status':status,'slot':slot,'nearest':nearest}
