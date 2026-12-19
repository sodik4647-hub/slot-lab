"""Prove documented UTC-only operation with no regional zone database."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import os
import subprocess
import sys

from operator_support import APP, file_mark, request, server
from paper_studio import query, rules


def main():
    raw_berlin = APP / 'examples' / 'paper-studio-demo-backup.json'
    bern = file_mark(raw_berlin)
    command = [sys.executable, '-s', '-S', '-B', str(APP / 'server.py')]
    with TemporaryDirectory(prefix='Slot Lab no regional data ') as tmp, patch.dict(os.environ, {'PYTHONTZPATH': ''}):
        dirpath = Path(tmp)
        db = dirpath / 'UTC.json'
        with server(db, command=command) as port:
            assert request(port, '/api/zones') == {'zones': ['UTC']}
            state = request(port, '/api/state')
            assert state['zone'] == 'UTC' and not db.exists()
            state.pop('schema')
            state['zone'] = 'Europe/Berlin'
            assert request(port, '/api/workspace', state, method='PUT', expect=400)['error'] == 'invalid'
            assert not db.exists(), 'unavailable zone should not write'
            state['zone'] = 'UTC'
            state['weekly']['1'] = rules([('10:00', '11:00')])
            saved = request(port, '/api/workspace', state, method='PUT')
            mark = file_mark(db)
            result = request(port, '/api/suggest', query(saved['revision'], '2026-10-26'))['suggestions']
            assert [v['start'] for v in result['slots']] == ['2026-10-26T10:00+00:00', '2026-10-26T10:30+00:00'], result
            assert file_mark(db) == mark
        external = subprocess.run([*command, 'inspect-backup', str(raw_berlin)], cwd=dirpath, capture_output=True, timeout=5)
        assert external.returncode != 0 and file_mark(raw_berlin) == bern
    print('PASS: Python without site-packages or regional database offers UTC, refuses unavailable Berlin safely, and does not write on previews')


if __name__ == '__main__':
    main()
