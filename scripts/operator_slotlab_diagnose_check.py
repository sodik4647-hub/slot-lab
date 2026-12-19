"""Read-only requested-start diagnosis for the fictional paper studio."""

from pathlib import Path
from tempfile import TemporaryDirectory

from operator_support import APP, cli, file_mark, request, server
from paper_studio import interval, query, rules, workspace

MONDAY = '2026-10-26'


def input_for(revision, date, start, duration=30, step=30):
    return {'revision': revision, 'date': date, 'startTime': start,
            'durationMinutes': duration, 'stepMinutes': step}


def diagnose(port, payload, expected):
    response = request(port, '/api/diagnose', payload)
    value = response['diagnosis']
    assert response['revision'] == payload['revision']
    assert set(value) == {'zone', 'date', 'startTime', 'endTime', 'durationMinutes', 'stepMinutes',
                          'rule', 'status', 'slot', 'nearest'}, value
    assert value['status'] == expected, (payload, value)
    assert value['zone'] == 'Europe/Berlin' and value['date'] == payload['date']
    assert (value['slot'] is not None) == (expected == 'available'), value
    assert len(value['nearest']) <= 3
    assert all(set(row) == {'date', 'startTime', 'endTime', 'start', 'end'} for row in value['nearest']), value
    return value


def main():
    source = APP / 'examples' / 'paper-studio-demo-backup.json'
    original = file_mark(source)
    with TemporaryDirectory(prefix='Slot Lab почему не подходит ') as tmp:
        folder = Path(tmp)
        target = folder / 'Студия проверка начала.json'
        cli(folder, 'restore-backup', source, '--db', target)
        with server(target) as port:
            previous = file_mark(target)
            live = request(port, '/api/state')
            rev = live['revision']
            for day, at, step, status, nearest in [
                (MONDAY, '09:30', 30, 'busy', ['10:00', '10:30', '12:00']),
                (MONDAY, '10:45', 15, 'break', ['10:30', '10:15', '10:00']),
                (MONDAY, '10:10', 30, 'off_grid', ['10:00', '10:30', '12:00']),
                (MONDAY, '13:45', 15, 'ends_after_opening', ['13:30', '13:15', '13:00']),
                ('2026-10-27', '10:00', 30, 'closed', []),
                ('2026-10-29', '09:00', 30, 'outside_opening', ['15:00', '15:30']),
                ('2026-10-25', '02:00', 30, 'ambiguous_start', ['01:00', '03:00', '03:30']),
                ('2026-03-29', '02:00', 30, 'nonexistent_start', ['01:00', '03:00', '03:30']),
            ]:
                result = diagnose(port, input_for(rev, day, at, step=step), status)
                assert [v['startTime'] for v in result['nearest']] == nearest, result
            yes = diagnose(port, input_for(rev, MONDAY, '10:10', step=5), 'available')
            offered = request(port, '/api/suggest', query(rev, MONDAY, step=5))['suggestions']['slots']
            assert yes['slot'] == next(s for s in offered if s['startTime'] == '10:10'), yes
            assert yes['slot']['start'] == '2026-10-26T10:10+01:00' and yes['nearest'] == [], yes
            assert request(port, '/api/diagnose', input_for(rev, MONDAY, '24:00'), expect=400)['error'] == 'invalid'
            assert request(port, '/api/state') == live and file_mark(target) == previous

            changed = workspace(rev)
            changed['exceptions'][-1] = {'date': '2026-10-29', **rules([('09:00', '10:00')])}
            changed['busy'] += [
                interval('2026-10-29T09:00+01:00', '2026-10-29T09:07+01:00'),
                interval('2026-10-29T09:44+01:00', '2026-10-29T10:00+01:00'),
            ]
            current = request(port, '/api/workspace', changed, method='PUT')
            revised = file_mark(target)
            assert current['revision'] == rev + 1 and revised != previous
            old = request(port, '/api/diagnose', input_for(rev, '2026-10-29', '09:00', step=5), expect=409)
            assert set(old) == {'error', 'message'} and old['error'] == 'stale', old
            picked_date = input_for(current['revision'], '2026-10-29', '09:00', step=5)
            quiet = diagnose(port, picked_date, 'busy')
            assert [v['startTime'] for v in quiet['nearest']] == ['09:10'], quiet
            assert not any(private in str(quiet) for private in ('09:07', '09:44')), quiet
            assert file_mark(target) == revised

        with server(target) as reopened:
            assert diagnose(reopened, picked_date, 'busy') == quiet
        assert file_mark(target) == revised
    assert file_mark(source) == original
    print('PASS: exact existing request reasons, earlier tie nearest/day cutoff, available slot matches real preview, failure without exposing busy sources, no writes, stale recheck and restart')


if __name__ == '__main__':
    main()
