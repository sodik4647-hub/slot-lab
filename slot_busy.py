"""Read-only explicit-offset helper for separately selected busy boundaries."""

from __future__ import annotations

from slot_data import (_calendar, _clock, _exact_dict, _get_zone, _utc_text,
                       _wall_candidates, _wall_text)


def _boundary(date_text,time_text,zone):
    day = _calendar(date_text)
    minute = _clock(time_text)
    choices = []
    for absolute in _wall_candidates(day,minute,zone):
        local = absolute.astimezone(zone).isoformat(timespec='minutes')
        choices.append({'local':local,'utc':_utc_text(absolute),'offset':local[16:]})
    status = ('nonexistent','unique','ambiguous')[len(choices)]
    return {'date':day.isoformat(),'time':_wall_text(minute),'status':status,'choices':choices}


def resolve_busy(zone,options):
    """Return UTC-ordered endpoint choices, not a match, draft or booking.

    Endpoints are independent. In a repeated hour, a nominally earlier end
    can follow a later displayed start if the operator chooses distinct folds.
    Only ordinary workspace save checks the selected pair's positive UTC length.
    """
    _exact_dict(options,('startDate','startTime','endDate','endTime'),
                'Нужны местные дата и время начала и окончания.')
    provider = _get_zone(zone)
    return {'zone':zone,'start':_boundary(options['startDate'],options['startTime'],provider),
            'end':_boundary(options['endDate'],options['endTime'],provider)}
