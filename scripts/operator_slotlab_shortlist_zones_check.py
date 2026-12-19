"""Compare a synthetic Berlin shortlist with Los Angeles; no change to the work zone."""

from datetime import datetime
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from operator_slotlab_shortlist_check import EXPECTED, FIRST, LAST, PICKS
from operator_support import APP, cli, file_mark, request, server
from paper_studio import interval, query, workspace

DESTINATION = 'America/Los_Angeles'
CONVERTED = [
    {'sourceStart': '2026-10-25T01:00+02:00', 'sourceEnd': '2026-10-25T01:30+02:00',
     'start': '2026-10-24T16:00-07:00', 'end': '2026-10-24T16:30-07:00'},
    {'sourceStart': '2026-10-25T03:00+01:00', 'sourceEnd': '2026-10-25T03:30+01:00',
     'start': '2026-10-24T19:00-07:00', 'end': '2026-10-24T19:30-07:00'},
    {'sourceStart': '2026-10-26T13:30+01:00', 'sourceEnd': '2026-10-26T14:00+01:00',
     'start': '2026-10-26T05:30-07:00', 'end': '2026-10-26T06:00-07:00'},
]
EXPECTED_TWO = ('Предлагаемое время: Europe/Berlin и America/Los_Angeles. Длительность: 30 мин.\n'
                '1. Europe/Berlin: 2026-10-25T01:00+02:00 → 2026-10-25T01:30+02:00\n'
                '   America/Los_Angeles: 2026-10-24T16:00-07:00 → 2026-10-24T16:30-07:00\n'
                '2. Europe/Berlin: 2026-10-25T03:00+01:00 → 2026-10-25T03:30+01:00\n'
                '   America/Los_Angeles: 2026-10-24T19:00-07:00 → 2026-10-24T19:30-07:00\n'
                '3. Europe/Berlin: 2026-10-26T13:30+01:00 → 2026-10-26T14:00+01:00\n'
                '   America/Los_Angeles: 2026-10-26T05:30-07:00 → 2026-10-26T06:00-07:00\n'
                'Выбор времени не является бронированием.\n')


def main():
    source = APP / 'examples' / 'paper-studio-demo-backup.json'
    original = file_mark(source)
    with TemporaryDirectory(prefix='Slot Lab второй пояс ') as tmp:
        folder = Path(tmp)
        target = folder / 'Студия время в двух поясах.json'
        cli(folder, 'restore-backup', source, '--db', target)
        with server(target) as port:
            state = request(port, '/api/state')
            rev = state['revision']
            mark = file_mark(target)
            scope = dict(query(rev, FIRST, LAST), selected=PICKS)
            plain = request(port, '/api/shortlist', scope)['shortlist']
            _, old_txt = request(port, '/api/shortlist', dict(scope, format='text'), raw=True)
            assert plain['text'] == EXPECTED and old_txt == EXPECTED.encode() and 'comparison' not in plain

            dual_query = dict(scope, comparisonZone=DESTINATION)
            both = request(port, '/api/shortlist', dual_query)['shortlist']
            assert both['comparison'] == {'zone': DESTINATION, 'slots': CONVERTED}, both
            assert both['text'] == EXPECTED_TWO, repr(both['text'])
            assert {k: v for k, v in both.items() if k not in ('comparison', 'text')} == {k: v for k, v in plain.items() if k != 'text'}
            for row in both['comparison']['slots']:
                assert datetime.fromisoformat(row['sourceStart']) == datetime.fromisoformat(row['start']), row
                assert datetime.fromisoformat(row['sourceEnd']) == datetime.fromisoformat(row['end']), row
            headers, offered = request(port, '/api/shortlist', dict(dual_query, format='text'), raw=True)
            assert offered == EXPECTED_TWO.encode() and 'slot-lab-shortlist.txt' in {k.lower(): v for k, v in headers.items()}['content-disposition']

            for invalid in (None, '', 'Europe/Berlin', 'Moon/Tranquility'):
                assert request(port, '/api/shortlist', dict(scope, comparisonZone=invalid), expect=400)['error'] == 'invalid'
            assert file_mark(target) == mark and request(port, '/api/state') == state

            # An unrelated late edit still invalidates the displayed revision; the read is never a write.
            change = workspace(rev)
            change['busy'].append(interval('2026-10-26T15:00+01:00', '2026-10-26T15:30+01:00'))
            current = request(port, '/api/workspace', change, method='PUT')
            changed_mark = file_mark(target)
            h_stale, b_stale = request(port, '/api/shortlist', dict(dual_query, format='text'), expect=409, raw=True)
            assert json.loads(b_stale)['error'] == 'stale' and 'content-disposition' not in {k.lower() for k in h_stale}
            fresh = request(port, '/api/shortlist', dict(dual_query, revision=current['revision']))['shortlist']
            assert fresh == both and file_mark(target) == changed_mark
            state_after = request(port, '/api/state')
            assert state_after == current and state_after['zone'] == 'Europe/Berlin' and 'comparisonZone' not in state_after
    assert file_mark(source) == original
    print('PASS: actual Berlin–Los Angeles two previous dates, all six endpoints are the same UTC instants, exact dual/omitted TXT and legacy JSON shape, invalid/stale zones refused, no persisted second zone')


if __name__ == '__main__':
    main()
