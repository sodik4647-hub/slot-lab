"""Read the English guide and drive the actual Russian UI in local Chromium."""

import csv
import io
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

from operator_slotlab_check import MONDAY, SIX
from operator_support import APP, cli, file_mark, request, server


def browser_check(folder, binary):
    source = APP / 'examples' / 'paper-studio-demo-backup.json'
    source_mark = file_mark(source)
    target = folder / 'План для браузера.json'
    cli(folder, 'restore-backup', source, '--db', target)
    original = file_mark(target)

    with server(target, command=['sh', str(APP / 'run.sh')]) as port, sync_playwright() as pw:
        address = f'http://127.0.0.1:{port}'
        browser = pw.chromium.launch(executable_path=binary, headless=True, args=['--no-sandbox'])
        session = browser.new_context(accept_downloads=True, locale='en-US', timezone_id='Pacific/Honolulu',
                                      viewport={'width': 360, 'height': 820})
        blocked, writes, script_errors = [], [], []

        def guarded(route):
            req = route.request
            url = urlsplit(req.url)
            if url.scheme != 'http' or url.netloc != f'127.0.0.1:{port}':
                blocked.append(req.url)
                return route.abort()
            if req.method in ('PUT', 'PATCH', 'DELETE'):
                writes.append((req.method, url.path))
            return route.continue_()

        session.route('**/*', guarded)
        page = session.new_page()
        page.on('pageerror', lambda error: script_errors.append(str(error)))
        page.goto(address)
        proposal_panel = page.get_by_role('region', name='Предложения окон', exact=True)
        calculate = page.get_by_role('button', name='Рассчитать окна', exact=True)
        export = page.get_by_role('button', name='Скачать предложения (CSV)', exact=True)
        offers = page.get_by_role('list', name='Предложенные свободные окна', exact=True).get_by_role('listitem')
        start = page.get_by_label('С даты', exact=True)
        end = page.get_by_label('По дату', exact=True)
        start.fill(MONDAY)
        end.fill('')
        proposal_panel.get_by_label('Длительность, мин.', exact=True).fill('30')
        proposal_panel.get_by_label('Шаг начала, мин.', exact=True).fill('30')
        expect(calculate).to_be_enabled()
        calculate.click()
        expect(offers).to_have_count(6)
        for row, time in zip(offers.all(), SIX):
            expect(row).to_contain_text(time)
        expect(offers.first).to_contain_text('+01:00')
        expect(export).to_be_enabled()
        with page.expect_download() as downloaded:
            export.click()
        result = downloaded.value
        assert result.suggested_filename == 'slot-lab-suggestions.csv', result.suggested_filename
        csv_rows = list(csv.DictReader(io.StringIO(result.path().read_bytes().decode('utf-8-sig'))))
        assert [row['startTime'] for row in csv_rows] == SIX
        assert {row['zone'] for row in csv_rows} == {'Europe/Berlin'}
        assert file_mark(target) == original and not writes

        start.fill('2026-10-27')
        expect(export).to_be_hidden()
        calculate.click()
        expect(page.get_by_text('Под эти даты, длительность и шаг нет свободных окон.', exact=True)).to_be_visible()
        expect(offers).to_have_count(0)
        start.fill('2026-03-29')
        calculate.click()
        expect(offers).to_have_count(5)
        expect(offers.first).to_contain_text('+01:00')
        expect(offers.nth(1)).to_contain_text('+02:00')
        start.fill('2026-10-25')
        calculate.click()
        expect(offers).to_have_count(5)
        expect(offers.first).to_contain_text('+02:00')
        expect(offers.nth(1)).to_contain_text('+01:00')
        start.fill(MONDAY)
        calculate.click()
        expect(offers).to_have_count(6)

        with page.expect_download() as downloaded:
            page.get_by_role('link', name='Скачать копию JSON', exact=True).click()
        result = downloaded.value
        assert result.suggested_filename == 'slot-lab-workspace.json'
        copy = folder / 'Скачанная копия.json'
        result.save_as(copy)
        assert copy.read_bytes() == original[0]
        assert file_mark(target) == original and not writes

        second = session.new_page()
        second.on('pageerror', lambda error: script_errors.append(str(error)))
        second.goto(address)
        second.get_by_role('button', name='Добавить занятость', exact=True).click()
        second.get_by_label('Начало со смещением', exact=True).fill('2026-10-26T12:00+01:00')
        second.get_by_label('Конец со смещением', exact=True).fill('2026-10-26T12:30+01:00')
        with second.expect_response(lambda r: r.url.endswith('/api/workspace') and r.request.method == 'PUT') as applied:
            second.get_by_role('button', name='Сохранить интервал', exact=True).click()
        assert applied.value.status == 200, applied.value.text()
        assert writes == [('PUT', '/api/workspace')], writes
        changed_mark = file_mark(target)
        assert changed_mark[0] != original[0]

        bad_downloads = []
        page.on('download', lambda download: bad_downloads.append(download))
        with page.expect_response(lambda r: r.url.endswith('/api/suggest') and r.status == 409) as stale:
            export.click()
        assert stale.value.json()['error'] == 'stale'
        expect(export).to_be_hidden()
        expect(start).to_have_value(MONDAY)
        assert not bad_downloads and file_mark(target) == changed_mark
        assert request(port, '/api/state')['revision'] == 2
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
        assert not blocked and not script_errors, (blocked, script_errors)
        browser.close()

    isolated = folder / 'Восстановлено из UI.json'
    cli(folder, 'inspect-backup', copy)
    cli(folder, 'restore-backup', copy, '--db', isolated)
    assert isolated.read_bytes() == copy.read_bytes() == source_mark[0]
    assert file_mark(target) == changed_mark and file_mark(source) == source_mark


def main():
    with TemporaryDirectory(prefix='Slot Lab chromium оператор ') as tmp:
        browser_check(Path(tmp), os.environ.get('SL_CHROMIUM'))
    print('PASS: real Chromium 360, English browser locale and Honolulu browser zone; documented Russian controls, exact Berlin starts, DST, explicit local edit, stale export refused, exact isolated recovery; no outside requests')


if __name__ == '__main__':
    main()
