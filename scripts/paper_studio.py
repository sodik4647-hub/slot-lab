"""Synthetic inputs documented in examples/paper-studio.md. No real appointments."""


def interval(start, end):
    return {'start': start, 'end': end}


def rules(openings=(), breaks=()):
    return {'openings': [interval(*span) for span in openings], 'breaks': [interval(*span) for span in breaks]}


def workspace(revision):
    weekly = {str(day): rules() for day in range(1, 8)}
    weekly['1'] = rules([('09:00', '14:00')], [('11:00', '12:00')])
    weekly['2'] = rules([('09:00', '11:00')])
    weekly['4'] = rules([('09:00', '11:00')])
    weekly['7'] = rules([('01:00', '05:00')])
    return {
        'revision': revision,
        'zone': 'Europe/Berlin',
        'weekly': weekly,
        'exceptions': [
            {'date': '2026-10-27', **rules()},
            {'date': '2026-10-29', **rules([('15:00', '16:00')])},
        ],
        'busy': [
            interval('2026-10-26T09:00+01:00', '2026-10-26T09:30+01:00'),
            interval('2026-10-26T09:30+01:00', '2026-10-26T10:00+01:00'),
            interval('2026-10-25T02:30+02:00', '2026-10-25T02:30+01:00'),
        ],
    }


def query(revision, start, end=None, *, duration=30, step=30, **extra):
    options = dict(revision=revision, fromDate=start, durationMinutes=duration, stepMinutes=step, **extra)
    if end is not None:
        options['toDate'] = end
    return options
