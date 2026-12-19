"""Exercise the local V2 shortlist in Chromium without touching a system clipboard."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from playwright.sync_api import Error, expect, sync_playwright

from operator_slotlab_shortlist_check import EXPECTED, FIRST, LAST, MONDAY
from operator_support import APP, cli, file_mark, request, server


def browser_check(folder, binary):
    demo = APP / 'examples' / 'paper-studio-demo-backup.json'
    original = file_mark(demo)
    target = folder / 'Студия для выбора Chromium.json'
    cli(folder, 'restore-backup', demo, '--db', target)
    mark = file_mark(target)

    with server(target) as port, sync_playwright() as pw:
        address = f'http://127.0.0.1:{port}'
        browser = pw.chromium.launch(executable_path=binary, headless=True, args=['--no-sandbox'])
        session = browser.new_context(accept_downloads=True, locale='en-US', timezone_id='Pacific/Honolulu',
                                      viewport={'width': 360, 'height': 820})
        session.add_init_script('''
          window.opClipboard = [];
          Object.defineProperty(navigator, 'clipboard', { configurable: true,
            value: { writeText: async (value) => { window.opClipboard.push(value); } } });
        ''')
        requests, outside, errors = [], [], []

        def guarded(route):
            req = route.request
            endpoint = urlsplit(req.url)
            if endpoint.scheme != 'http' or endpoint.netloc != f'127.0.0.1:{port}':
                outside.append(req.url)
                return route.abort()
            requests.append((req.method, endpoint.path))
            return route.continue_()

        session.route('**/*', guarded)
        page = session.new_page()
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.goto(address)
        proposal_panel = page.get_by_role('region', name='Предложения окон', exact=True)
        first = page.get_by_label('С даты', exact=True)
        last = page.get_by_label('По дату', exact=True)
        step = proposal_panel.get_by_label('Шаг начала, мин.', exact=True)
        calculate = page.get_by_role('button', name='Рассчитать окна', exact=True)
        slots = page.get_by_role('list', name='Предложенные свободные окна', exact=True).get_by_role('listitem')
        prepare = page.get_by_role('button', name='Подготовить текст', exact=True)
        copy = page.get_by_role('button', name='Скопировать текст', exact=True)
        download = page.get_by_role('button', name='Скачать текст (.txt)', exact=True)
        text = page.locator('#shortlist-text')
        first.fill(FIRST)
        last.fill(LAST)
        step.fill('30')

        def calculate_and_select():
            calculate.click()
            expect(slots).to_have_count(11)
            for day, displayed in ((MONDAY, '13:30'), (FIRST, '03:00'), (FIRST, '01:00')):
                slots.filter(has_text=day).filter(has_text=f'{displayed}–').get_by_role('checkbox').check()
            expect(prepare).to_be_enabled()

        calculate_and_select()
        assert not [r for r in requests if r[1] == '/api/shortlist']
        assert page.evaluate('window.opClipboard.length') == 0 and file_mark(target) == mark

        late = []

        def hold_response(route):
            actual = route.fetch(timeout=5000)
            assert actual.status == 200 and actual.json()['shortlist']['text'] == EXPECTED
            late.append((route, actual))
            page.evaluate("() => { document.documentElement.dataset.opResponseHeld = 'yes'; }")

        page.route('**/api/shortlist', hold_response)
        prepare.click()
        expect(page.locator('html')).to_have_attribute('data-op-response-held', 'yes')
        last.fill('2026-10-28')
        route, actual = late.pop()
        try:
            route.fulfill(response=actual)
        except Error:
            # The invalidated request may already have been canceled by AbortController.
            pass
        page.unroute('**/api/shortlist', hold_response)
        expect(text).to_be_hidden()
        assert page.evaluate('window.opClipboard.length') == 0 and file_mark(target) == mark

        last.fill(LAST)
        calculate_and_select()
        prepare.click()
        expect(text).to_have_value(EXPECTED)
        assert page.evaluate('window.opClipboard.length') == 0
        with page.expect_response(lambda r: r.url.endswith('/api/shortlist') and r.status == 200):
            copy.click()
        expect(page.locator('#shortlist-feedback')).to_contain_text('Проверенный текст скопирован')
        assert page.evaluate('window.opClipboard') == [EXPECTED]
        with page.expect_download() as downloaded:
            download.click()
        result = downloaded.value
        assert result.suggested_filename == 'slot-lab-shortlist.txt'
        assert result.path().read_bytes() == EXPECTED.encode()
        assert not any(r[0] == 'PUT' for r in requests) and file_mark(target) == mark

        second = session.new_page()
        second.on('pageerror', lambda e: errors.append(str(e)))
        second.goto(address)
        second.get_by_role('button', name='Добавить занятость', exact=True).click()
        second.get_by_label('Начало со смещением', exact=True).fill('2026-10-26T13:30+01:00')
        second.get_by_label('Конец со смещением', exact=True).fill('2026-10-26T14:00+01:00')
        with second.expect_response(lambda r: r.url.endswith('/api/workspace') and r.request.method == 'PUT') as applied:
            second.get_by_role('button', name='Сохранить интервал', exact=True).click()
        assert applied.value.status == 200
        changed = file_mark(target)
        assert changed != mark and [r for r in requests if r[0] == 'PUT'] == [('PUT', '/api/workspace')]
        with page.expect_response(lambda r: r.url.endswith('/api/shortlist') and r.status == 409) as stale:
            copy.click()
        assert stale.value.json()['error'] == 'stale'
        expect(text).to_be_hidden()
        expect(first).to_have_value(FIRST)
        expect(last).to_have_value(LAST)
        assert page.evaluate('window.opClipboard.length') == 1, 'stale action touched the clipboard'
        assert file_mark(target) == changed and request(port, '/api/state')['revision'] == 2

        # Two picks from different visible pages remain selections, not a bulk choice.
        first.fill(MONDAY)
        last.fill('2026-10-29')
        step.fill('5')
        calculate.click()
        expect(slots).to_have_count(20)
        slots.filter(has_text=MONDAY).filter(has_text='10:00–').get_by_role('checkbox').check()
        page.get_by_role('button', name='Дальше', exact=True).click()
        expect(slots).to_have_count(7)
        slots.filter(has_text='2026-10-29').filter(has_text='15:30–').get_by_role('checkbox').check()
        prepare.click()
        expect(text).to_be_visible()
        two = text.input_value().splitlines()
        assert two[1:-1] == [
            '2026-10-26T10:00+01:00 → 2026-10-26T10:30+01:00',
            '2026-10-29T15:30+01:00 → 2026-10-29T16:00+01:00',
        ], two
        page.evaluate("() => { navigator.clipboard.writeText = async () => { throw new DOMException('Denied', 'NotAllowedError'); }; }")
        copy.click()
        expect(page.get_by_text('Автокопирование недоступно. Текст выделен; скопируйте его вручную.', exact=True)).to_be_visible()
        assert text.evaluate('(el) => document.activeElement === el && el.selectionStart === 0 && el.selectionEnd === el.value.length')
        assert page.evaluate('window.opClipboard.length') == 1 and file_mark(target) == changed
        assert not outside and not errors, (outside, errors)
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
        browser.close()
    assert file_mark(demo) == original


def main():
    with TemporaryDirectory(prefix='Slot Lab shortlist Chromium ') as tmp:
        browser_check(Path(tmp), os.environ.get('SL_CHROMIUM'))
    print('PASS: real Chromium 360, explicit multi-page picks, delayed old response rejected, exact TXT, explicit instrumented copy with denial fallback, stale copy blocked after actual second-tab edit, no workspace writes by shortlist')


if __name__ == '__main__':
    main()
