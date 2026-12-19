"""Synthetic real-server / CLI acceptance and reproducible bundled demo generator."""

from argparse import ArgumentParser
import csv
import hashlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from operator_support import APP, cli, file_mark, request, server
from paper_studio import interval, query, rules, workspace

MONDAY = '2026-10-26'
SIX = ['10:00', '10:30', '12:00', '12:30', '13:00', '13:30']
SWITCH = ['01:00', '03:00', '03:30', '04:00', '04:30']


def suggest(port, revision, start, end=None, **extra):
    value = request(port, '/api/suggest', query(revision, start, end, **extra))
    assert value['revision'] == revision, value
    return value['suggestions']


def backup(port, db):
    headers, contents = request(port, '/api/backup', raw=True)
    headers = {key.lower(): value for key, value in headers.items()}
    assert 'slot-lab-workspace.json' in headers['content-disposition'], headers
    assert contents == db.read_bytes(), 'downloaded JSON differs from the canonical workspace'
    return contents


def exercise(folder):
    initial = folder / 'Студия-до.json'
    with server(initial) as port:
        zones = request(port, '/api/zones')['zones']
        assert {'UTC', 'Europe/Berlin'} <= set(zones), 'requires real IANA tzdata to run the Berlin example'
        empty = request(port, '/api/state')
        assert empty['revision'] == 0 and not initial.exists(), empty
        current = request(port, '/api/workspace', workspace(empty['revision']), method='PUT')
        rev = current['revision']
        assert rev == 1 and current['zone'] == 'Europe/Berlin', current
        mark = file_mark(initial)
        expected_busy = [
            interval('2026-10-25T00:30Z', '2026-10-25T01:30Z'),
            interval('2026-10-26T08:00Z', '2026-10-26T08:30Z'),
            interval('2026-10-26T08:30Z', '2026-10-26T09:00Z'),
        ]
        assert current['busy'] == expected_busy, current['busy']

        monday = suggest(port, rev, MONDAY)
        assert monday['total'] == 6 and not monday['truncated'], monday
        assert [row['startTime'] for row in monday['slots']] == SIX, monday
        assert monday['slots'][0]['start'] == '2026-10-26T10:00+01:00', monday
        week = suggest(port, rev, '2026-10-25', '2026-10-29')
        assert [(d['date'], d['rule'], d['status'], d['count']) for d in week['days']] == [
            ('2026-10-25', 'weekly', 'available', 5), (MONDAY, 'weekly', 'available', 6),
            ('2026-10-27', 'exception', 'closed', 0), ('2026-10-28', 'weekly', 'closed', 0),
            ('2026-10-29', 'exception', 'available', 2),
        ], week['days']
        assert [row['startTime'] for row in week['slots'] if row['date'] == '2026-10-29'] == ['15:00', '15:30'], week

        for day, earlier, later in [('2026-03-29', '+01:00', '+02:00'), ('2026-10-25', '+02:00', '+01:00')]:
            switch = suggest(port, rev, day)
            assert [row['startTime'] for row in switch['slots']] == SWITCH, switch
            assert [row['start'][-6:] for row in switch['slots']] == [earlier] + [later] * 4, switch
            assert switch['days'][0]['skippedDst'] == 3, switch

        headers, contents = request(port, '/api/suggest', query(rev, MONDAY, format='csv'), raw=True)
        headers = {key.lower(): value for key, value in headers.items()}
        assert 'slot-lab-suggestions.csv' in headers['content-disposition'] and contents.startswith(b'\xef\xbb\xbf')
        reader = csv.DictReader(io.StringIO(contents.decode('utf-8-sig')))
        rows = list(reader)
        assert reader.fieldnames == ['date', 'startTime', 'endTime', 'start', 'end', 'zone'], reader.fieldnames
        assert rows == [dict(row, zone='Europe/Berlin') for row in monday['slots']], rows

        bad = workspace(rev)
        bad['busy'].append(interval('2026-10-26T13:00', '2026-10-26T13:30'))
        assert request(port, '/api/workspace', bad, method='PUT', expect=400)['error'] == 'invalid'
        assert request(port, '/api/suggest', query(rev, MONDAY, '2026-11-09'), expect=400)['error'] == 'invalid'
        assert file_mark(initial) == mark and request(port, '/api/state') == current, 'preview or invalid input changed disk'
        original_bytes = backup(port, initial)

        changed = workspace(rev)
        changed['exceptions'].append({'date': '2026-10-25', **rules([('01:00', '05:00')], [('02:15', '02:30')])})
        newer = request(port, '/api/workspace', changed, method='PUT')
        assert newer['revision'] == rev + 1, newer
        updated_mark = file_mark(initial)
        stale = request(port, '/api/suggest', query(rev, MONDAY, format='csv'), expect=409)
        assert stale['error'] == 'stale', stale
        dead_day = suggest(port, newer['revision'], '2026-10-25')
        assert not dead_day['slots'] and dead_day['days'][0]['status'] == 'dst_unavailable', dead_day
        assert file_mark(initial) == updated_mark, 'stale export or transition preview wrote the live file'

    downloaded = folder / 'Отдельная копия.json'
    downloaded.write_bytes(original_bytes)
    meta = json.loads(cli(folder, 'inspect-backup', downloaded).stdout)
    assert meta == {'schema': 1, 'revision': 1, 'zone': 'Europe/Berlin', 'openingCount': 5,
                    'breakCount': 1, 'exceptionCount': 2, 'busyCount': 3}, meta
    restored = folder / 'Восстановлено отдельно.json'
    cli(folder, 'restore-backup', downloaded, '--db', restored)
    assert restored.read_bytes() == original_bytes == downloaded.read_bytes()
    cli(folder, 'restore-backup', downloaded, '--db', restored, good=False)
    assert restored.read_bytes() == original_bytes and file_mark(initial) == updated_mark
    with server(restored, command=['sh', str(APP / 'run.sh')]) as reopened:
        assert suggest(reopened, rev, MONDAY) == monday
        assert suggest(reopened, rev, '2026-10-25')['total'] == 5
    assert restored.read_bytes() == original_bytes and file_mark(initial) == updated_mark
    return original_bytes


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--write-demo', type=Path, help='optional new file for the verified canonical demo; never replaces')
    args = parser.parse_args()
    with TemporaryDirectory(prefix='Slot Lab оператор ') as tmp:
        raw = exercise(Path(tmp))
    if args.write_demo is not None:
        with args.write_demo.open('xb') as target:
            target.write(raw)
    else:
        assert raw == (APP / 'examples' / 'paper-studio-demo-backup.json').read_bytes(), 'bundled demo is out of sync'
    print(f'PASS: adjacent busy and break, exact exceptions, spring/fall offsets, stale/no-write CSV, isolated exact restore; demo {len(raw)} B SHA-256 {hashlib.sha256(raw).hexdigest()}')


if __name__ == '__main__':
    main()
