"""Synthetic visible-wall-clock resolution using real saved local workspaces."""

from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from operator_support import APP, cli, file_mark, request, server
from paper_studio import interval, query, workspace

MONDAY = '2026-10-26'
SPRING = '2026-03-29'
FALL = '2026-10-25'


def input_for(revision, start_day, start_time, end_day, end_time):
    return {'revision': revision, 'startDate': start_day, 'startTime': start_time,
            'endDate': end_day, 'endTime': end_time}


def resolve(port, data):
    reply = request(port, '/api/busy/resolve', data)
    assert reply['revision'] == data['revision']
    assert set(reply['resolution']) == {'zone', 'start', 'end'}, reply
    return reply['resolution']


def choice(local, utc, offset):
    return {'local': local, 'utc': utc, 'offset': offset}


def copy_workspace(state, *more_busy):
    payload = {key: value for key, value in state.items() if key != 'schema'}
    payload['busy'] = [*state['busy'], *more_busy]
    return payload


def main():
    source = APP / 'examples' / 'paper-studio-demo-backup.json'
    original = file_mark(source)
    with TemporaryDirectory(prefix='Slot Lab местное время ') as tmp:
        folder = Path(tmp)
        target = folder / 'Студия готовится.json'
        cli(folder, 'restore-backup', source, '--db', target)
        with server(target) as port:
            initial = request(port, '/api/state')
            rev = initial['revision']
            mark = file_mark(target)
            normal = input_for(rev, MONDAY, '13:15', MONDAY, '13:45')
            planned = resolve(port, normal)
            assert planned == {
                'zone': 'Europe/Berlin',
                'start': {'date': MONDAY, 'time': '13:15', 'status': 'unique', 'choices': [
                    choice('2026-10-26T13:15+01:00', '2026-10-26T12:15Z', '+01:00')]},
                'end': {'date': MONDAY, 'time': '13:45', 'status': 'unique', 'choices': [
                    choice('2026-10-26T13:45+01:00', '2026-10-26T12:45Z', '+01:00')]},
            }, planned
            between = lambda v: interval(v['start']['choices'][0]['local'], v['end']['choices'][0]['local'])
            before = request(port, '/api/suggest', query(rev, MONDAY))['suggestions']
            assert before['total'] == 6 and request(port, '/api/state') == initial and file_mark(target) == mark

            normal_saved = request(port, '/api/workspace', copy_workspace(initial, between(planned)), method='PUT')
            later = normal_saved['revision']
            assert later == rev + 1 and interval('2026-10-26T12:15Z', '2026-10-26T12:45Z') in normal_saved['busy']
            actual = request(port, '/api/suggest', query(later, MONDAY))['suggestions']
            assert [v['startTime'] for v in actual['slots']] == ['10:00', '10:30', '12:00', '12:30'], actual
            normal_mark = file_mark(target)
            h_stale, b_stale = request(port, '/api/busy/resolve', normal, expect=409, raw=True)
            assert b'"stale"' in b_stale and 'content-disposition' not in {k.lower() for k in h_stale}
            gap = resolve(port, input_for(later, SPRING, '02:15', SPRING, '03:15'))
            assert gap['start'] == {'date': SPRING, 'time': '02:15', 'status': 'nonexistent', 'choices': []}, gap
            assert gap['end']['choices'] == [choice('2026-03-29T03:15+02:00', '2026-03-29T01:15Z', '+02:00')], gap

            fold = resolve(port, input_for(later, FALL, '02:15', FALL, '02:15'))
            options = [choice('2026-10-25T02:15+02:00', '2026-10-25T00:15Z', '+02:00'),
                       choice('2026-10-25T02:15+01:00', '2026-10-25T01:15Z', '+01:00')]
            assert fold['start'] == fold['end'] == {'date': FALL, 'time': '02:15', 'status': 'ambiguous', 'choices': options}, fold
            upside_down = interval(options[1]['local'], options[0]['local'])
            assert request(port, '/api/workspace', copy_workspace(normal_saved, upside_down), method='PUT', expect=400)['error'] == 'invalid'
            assert file_mark(target) == normal_mark and request(port, '/api/state') == normal_saved
            selected = interval(options[0]['local'], options[1]['local'])
            fold_saved = request(port, '/api/workspace', copy_workspace(normal_saved, selected), method='PUT')
            assert fold_saved['revision'] == later + 1 and interval(options[0]['utc'], options[1]['utc']) in fold_saved['busy']
            raw = request(port, '/api/backup', raw=True)[1]
            assert raw == target.read_bytes()

        recovered = folder / 'Студия восстановлена.json'
        cli(folder, 'restore-backup', target, '--db', recovered)
        assert recovered.read_bytes() == raw
        with server(recovered) as reopened:
            assert request(reopened, '/api/state') == fold_saved

        # Another real IANA clock, kept entirely separate from the Berlin workspace.
        lord_howe = folder / 'Студия получасовая.json'
        with server(lord_howe) as other:
            local = workspace(request(other, '/api/state')['revision'])
            local['zone'] = 'Australia/Lord_Howe'
            state = request(other, '/api/workspace', local, method='PUT')
            extended_mark = file_mark(lord_howe)
            d, t = '2026-04-05', '01:45'
            half = resolve(other, input_for(state['revision'], d, t, d, t))['start']['choices']
            assert [item['offset'] for item in half] == ['+11:00', '+10:30'], half
            assert (datetime.fromisoformat(half[1]['local']) - datetime.fromisoformat(half[0]['local'])).total_seconds() == 1800
            assert file_mark(lord_howe) == extended_mark and file_mark(target)[0] == raw
    assert file_mark(source) == original
    print('PASS: real unique Berlin conversion, spring gap, one-hour fall offsets and reversed refusal, separate Lord Howe 30-minute fall transition, stale helper, no writes before explicit save, exact isolated recovery')


if __name__ == '__main__':
    main()
