"""Create and revalidate a fictional shortlist from known Berlin appointments."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from operator_support import APP, cli, file_mark, request, server
from paper_studio import interval, query, workspace

FIRST = '2026-10-25'
LAST = '2026-10-27'
MONDAY = '2026-10-26'
PICKS = [
    interval('2026-10-26T13:30+01:00', '2026-10-26T14:00+01:00'),
    interval('2026-10-25T03:00+01:00', '2026-10-25T03:30+01:00'),
    interval('2026-10-24T23:00Z', '2026-10-24T23:30Z'),
]
EXPECTED = ('Предлагаемое время: Europe/Berlin. Длительность: 30 мин.\n'
            '2026-10-25T01:00+02:00 → 2026-10-25T01:30+02:00\n'
            '2026-10-25T03:00+01:00 → 2026-10-25T03:30+01:00\n'
            '2026-10-26T13:30+01:00 → 2026-10-26T14:00+01:00\n'
            'Выбор времени не является бронированием.\n')


def main():
    demo = APP / 'examples' / 'paper-studio-demo-backup.json'
    demo_before = file_mark(demo)
    with TemporaryDirectory(prefix='Slot Lab мини-список ') as d:
        folder = Path(d)
        target = folder / 'Студия для выбора.json'
        cli(folder, 'restore-backup', demo, '--db', target)
        with server(target) as port:
            live = request(port, '/api/state')
            scope = query(live['revision'], FIRST, LAST)
            mark = file_mark(target)
            suggestions = request(port, '/api/suggest', scope)['suggestions']
            assert suggestions['total'] == 11
            data = request(port, '/api/shortlist', dict(scope, selected=PICKS))
            brief = data['shortlist']
            assert data['revision'] == live['revision']
            assert brief['count'] == 3 and brief['zone'] == 'Europe/Berlin'
            assert brief['fromDate'] == FIRST and brief['toDate'] == LAST
            assert [(s['date'], s['startTime']) for s in brief['slots']] == [
                (FIRST, '01:00'), (FIRST, '03:00'), (MONDAY, '13:30'),
            ], brief
            assert brief['text'] == EXPECTED, repr(brief['text'])

            head, raw = request(port, '/api/shortlist', dict(scope, selected=PICKS, format='text'), raw=True)
            head = {key.lower(): value for key, value in head.items()}
            assert head['content-type'].startswith('text/plain') and 'slot-lab-shortlist.txt' in head['content-disposition']
            assert raw.decode('utf-8') == EXPECTED
            for value in (scope | {'selected': PICKS[:1]}, scope | {'selected': [PICKS[1], PICKS[1]]},
                          scope | {'selected': [PICKS[0], interval('2026-10-26T09:30+01:00', '2026-10-26T10:00+01:00')]}):
                assert request(port, '/api/shortlist', value, expect=400)['error'] == 'invalid'
            assert file_mark(target) == mark and request(port, '/api/state') == live

            edit = workspace(live['revision'])
            edit['busy'].append(PICKS[0])
            changed = request(port, '/api/workspace', edit, method='PUT')
            revised_mark = file_mark(target)
            assert changed['revision'] == live['revision'] + 1 and revised_mark[0] != mark[0]
            head, stale = request(port, '/api/shortlist', dict(scope, selected=PICKS, format='text'), expect=409, raw=True)
            assert json.loads(stale)['error'] == 'stale' and 'content-disposition' not in {k.lower() for k in head}
            assert request(port, '/api/shortlist', dict(scope, revision=changed['revision'], selected=PICKS), expect=400)['error'] == 'invalid'
            current = request(port, '/api/shortlist', dict(scope, revision=changed['revision'], selected=PICKS[1:]))['shortlist']
            assert current['count'] == 2 and '2026-10-26T13:30' not in current['text']
            assert file_mark(target) == revised_mark
    assert file_mark(demo) == demo_before
    print('PASS: three explicitly selected verified starts sorted with Berlin offsets; immutable preview/copy source, invalid/stale text refusal and true two-row recheck after a change')


if __name__ == '__main__':
    main()
