"""Independent second-zone check in Chromium with local-only clipboard instrumentation."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from playwright.sync_api import Error, expect, sync_playwright

from operator_slotlab_shortlist_check import EXPECTED, FIRST, LAST, MONDAY
from operator_slotlab_shortlist_zones_check import DESTINATION, EXPECTED_TWO
from operator_support import APP, cli, file_mark, request, server


def browser_check(folder, binary):
    demo = APP / 'examples' / 'paper-studio-demo-backup.json'
    demo_mark = file_mark(demo)
    target = folder / 'Студия время в двух поясах Chromium.json'
    cli(folder, 'restore-backup', demo, '--db', target)
    mark = file_mark(target)

    with server(target) as port, sync_playwright() as pw:
        address = f'http://127.0.0.1:{port}'
        browser = pw.chromium.launch(executable_path=binary, headless=True, args=['--no-sandbox'])
        context = browser.new_context(accept_downloads=True, locale='en-US', timezone_id='Pacific/Honolulu',
                                      viewport={'width': 360, 'height': 820})
        context.set_default_timeout(8_000)
        context.add_init_script('''
          window.opClipboard = [];
          Object.defineProperty(navigator, 'clipboard', { configurable: true,
            value: { writeText: async (value) => { window.opClipboard.push(value); } } });
        ''')
        outside, writes, script_errors = [], [], []

        def guarded(route):
            req = route.request
            endpoint = urlsplit(req.url)
            if endpoint.scheme != 'http' or endpoint.netloc != f'127.0.0.1:{port}':
                outside.append(req.url)
                return route.abort()
            if req.method in ('PUT', 'PATCH', 'DELETE'):
                writes.append((req.method, endpoint.path))
            return route.continue_()

        context.route('**/*', guarded)
        page = context.new_page()
        page.on('pageerror', lambda e: script_errors.append(str(e)))
        page.goto(address)
        planner = page.get_by_role('region', name='Предложения окон', exact=True)
        planner.get_by_label('С даты', exact=True).fill(FIRST)
        planner.get_by_label('По дату', exact=True).fill(LAST)
        planner.get_by_label('Шаг начала, мин.', exact=True).fill('30')
        planner.get_by_role('button', name='Рассчитать окна', exact=True).click()
        slots = planner.get_by_role('list', name='Предложенные свободные окна', exact=True).get_by_role('listitem')
        expect(slots).to_have_count(11)
        for day, displayed in ((MONDAY, '13:30'), (FIRST, '03:00'), (FIRST, '01:00')):
            slots.filter(has_text=day).filter(has_text=f'{displayed}–').get_by_role('checkbox').check()

        second_zone = planner.get_by_label('Второй часовой пояс (необязательно)', exact=True)
        prepare = planner.get_by_role('button', name='Подготовить текст', exact=True)
        copy = planner.get_by_role('button', name='Скопировать текст', exact=True)
        download = planner.get_by_role('button', name='Скачать текст (.txt)', exact=True)
        feedback = planner.locator('#shortlist-feedback')
        text = planner.get_by_label('Короткий список для копирования', exact=True)
        comparison = planner.locator('#shortlist-comparison')
        rows = planner.locator('#shortlist-comparison-list').get_by_role('listitem')
        expect(second_zone).to_have_value('')
        second_zone.select_option(DESTINATION)

        held = []

        def hold_response(route):
            response = route.fetch(timeout=5000)
            assert response.status == 200 and response.json()['shortlist']['text'] == EXPECTED_TWO
            held.append((route, response))
            page.evaluate("() => { document.documentElement.dataset.opCompareHeld = 'yes'; }")

        page.route('**/api/shortlist', hold_response)
        prepare.click()
        expect(page.locator('html')).to_have_attribute('data-op-compare-held', 'yes')
        second_zone.select_option('UTC')
        route, stale_response = held.pop()
        try:
            route.fulfill(response=stale_response)
        except Error:
            pass  # The invalidated read can already have been canceled by AbortController.
        page.unroute('**/api/shortlist', hold_response)
        expect(text).to_be_hidden()
        expect(comparison).to_be_hidden()
        assert page.evaluate('window.opClipboard.length') == 0 and file_mark(target) == mark

        second_zone.select_option(DESTINATION)
        prepare.click()
        expect(text).to_have_value(EXPECTED_TWO)
        expect(comparison.get_by_role('heading', name='Время в двух поясах', exact=True)).to_be_visible()
        expect(rows).to_have_count(3)
        expect(rows.nth(0)).to_contain_text('2026-10-25')
        expect(rows.nth(0)).to_contain_text('2026-10-24')
        expect(rows.nth(1)).to_contain_text('2026-10-24')
        assert page.evaluate('window.opClipboard.length') == 0
        copy.click()
        expect(feedback).to_contain_text('Проверенный текст скопирован')
        assert page.evaluate('window.opClipboard') == [EXPECTED_TWO]
        with page.expect_download() as downloaded:
            download.click()
        item = downloaded.value
        assert item.suggested_filename == 'slot-lab-shortlist.txt' and item.path().read_bytes() == EXPECTED_TWO.encode()

        second_zone.select_option('')
        expect(text).to_be_hidden()
        expect(comparison).to_be_hidden()
        prepare.click()
        expect(text).to_have_value(EXPECTED)
        expect(comparison).to_be_hidden()
        copy.click()
        expect(feedback).to_contain_text('Проверенный текст скопирован')
        assert page.evaluate('window.opClipboard') == [EXPECTED_TWO, EXPECTED]
        with page.expect_download() as downloaded:
            download.click()
        assert downloaded.value.path().read_bytes() == EXPECTED.encode()

        second_zone.select_option(DESTINATION)
        prepare.click()
        expect(text).to_have_value(EXPECTED_TWO)
        assert not writes and file_mark(target) == mark and request(port, '/api/state')['zone'] == 'Europe/Berlin'
        other = context.new_page()
        other.on('pageerror', lambda e: script_errors.append(str(e)))
        other.goto(address)
        other.get_by_role('button', name='Добавить занятость', exact=True).click()
        other.get_by_label('Начало со смещением', exact=True).fill('2026-10-26T15:00+01:00')
        other.get_by_label('Конец со смещением', exact=True).fill('2026-10-26T15:30+01:00')
        with other.expect_response(lambda r: r.url.endswith('/api/workspace') and r.request.method == 'PUT') as applied:
            other.get_by_role('button', name='Сохранить интервал', exact=True).click()
        assert applied.value.status == 200
        changed = file_mark(target)
        with page.expect_response(lambda r: r.url.endswith('/api/shortlist') and r.status == 409) as stale:
            copy.click()
        assert stale.value.json()['error'] == 'stale'
        expect(text).to_be_hidden()
        assert page.evaluate('window.opClipboard.length') == 2 and file_mark(target) == changed
        assert writes == [('PUT', '/api/workspace')] and not outside and not script_errors, (writes, outside, script_errors)
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
        page.reload()
        expect(second_zone).to_have_value('')
        assert file_mark(target) == changed
        browser.close()
    assert file_mark(demo) == demo_mark


def main():
    with TemporaryDirectory(prefix='Slot Lab второй пояс Chromium ') as tmp:
        browser_check(Path(tmp), os.environ.get('SL_CHROMIUM'))
    print('PASS: real Chromium 360, earlier calendar dates shown in LA, late comparison invalidated, opt-in and omitted exact TXT/copy, stale second-tab blocked, no workspace effect or persisted preference')


if __name__ == '__main__':
    main()
