"""Use the real local executable and private temporary workspaces in operator checks."""

from contextlib import contextmanager
from http.client import HTTPConnection
from pathlib import Path
from secrets import token_hex
import json
import re
import signal
import subprocess
import sys
import time

APP = Path(__file__).resolve().parents[1]
BANNER = re.compile(rb'^Slot Lab: http://127\.0\.0\.1:(\d+)\s*$', re.M)


def request(port, route, payload=None, *, method=None, expect=200, raw=False):
    body = None if payload is None else json.dumps(payload, ensure_ascii=False).encode('utf-8')
    headers = {'Content-Type': 'application/json'} if body is not None else {}
    with_connection = HTTPConnection('127.0.0.1', port, timeout=5)
    try:
        with_connection.request(method or ('POST' if body is not None else 'GET'), route, body, headers)
        reply = with_connection.getresponse()
        data = reply.read()
        assert reply.status == expect, (route, expect, reply.status, data[:500])
        return (dict(reply.getheaders()), data) if raw else json.loads(data)
    finally:
        with_connection.close()


def cli(cwd, *args, good=True):
    result = subprocess.run([sys.executable, '-B', str(APP / 'server.py'), *map(str, args)],
                            cwd=cwd, capture_output=True, timeout=10)
    assert (result.returncode == 0) == good, (result.args, result.returncode, result.stdout, result.stderr)
    return result


@contextmanager
def server(db, *, cwd=None, command=None):
    cwd = cwd or db.parent
    argv = command or [sys.executable, '-B', str(APP / 'server.py')]
    log = cwd / ('slotlab-' + token_hex(4) + '.log')
    with log.open('wb') as output:
        proc = subprocess.Popen([*argv, '--db', str(db), '--port', '0'], cwd=cwd, stdin=subprocess.DEVNULL,
                                stdout=output, stderr=subprocess.STDOUT)
    try:
        stop_at = time.monotonic() + 10
        while time.monotonic() < stop_at and proc.poll() is None:
            banner = BANNER.search(log.read_bytes())
            if banner:
                yield int(banner[1]); break
            time.sleep(.025)
        else:
            raise RuntimeError(log.read_text(encoding='utf-8', errors='replace'))
    finally:
        if proc.poll() is None:
            proc.send_signal(signal.SIGINT)
            try:
                assert proc.wait(timeout=5) == 0, log.read_text(encoding='utf-8', errors='replace')
            except subprocess.TimeoutExpired:
                proc.kill(); proc.wait(timeout=5)
                raise


def file_mark(path):
    return path.read_bytes(), path.stat().st_mtime_ns
