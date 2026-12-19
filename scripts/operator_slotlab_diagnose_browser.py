"""Check a requested start and recheck after a real other-tab edit in Chromium."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

from operator_slotlab_diagnose_check import MONDAY
from operator_support import APP, cli, file_mark, request, server


def browser_check(folder, binary):
    demo = APP / 'examples' / 'paper-studio-demo-backup.json'
    original = file_mark(demo)
    target = folder / 'Студия проверка Chromium.json'
    cli(folder, 'restore-backup', demo, '--db', target)
    mark = file_mark(target)

    with server(target) as port, sync_playwright() as pw:
        address = f'http://127.0.0.1:{port}'
        browser = pw.chromium.launch(executable_path=binary, headless=True, args=['--no-sandbox'])
        session = browser.new_context(accept_downloads=True, locale='en-US', timezone_id='Pacific/Honolulu',
                                      viewport={'width': 360, 'height': 820})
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

        session.route('**/*', guarded)
        page = session.new_page()
        page.on('pageerror', lambda e: script_errors.append(str(e)))
        page.goto(address)
        proposal_panel = page.get_by_role('region', name='Предложения окон', exact=True)
        page.get_by_label('С даты', exact=True).fill(MONDAY)
        proposal_panel.get_by_label('Шаг начала, мин.', exact=True).fill('30')
        page.get_by_role('button', name='Рассчитать окна', exact=True).click()
        offers = page.get_by_role('list', name='Предложенные свободные окна', exact=True).get_by_role('listitem')
        expect(offers).to_have_count(6)
        offers.nth(0).get_by_role('checkbox').check()
        offers.nth(1).get_by_role('checkbox').check()
        page.get_by_role('button', name='Подготовить текст', exact=True).click()
        shortlist = page.get_by_label('Короткий список для копирования', exact=True)
        expect(shortlist).to_be_visible()
        selection = shortlist.input_value()

        section = page.get_by_role('region', name='Проверка времени', exact=True)
        day = section.get_by_label('Дата проверки', exact=True)
        start = section.get_by_label('Местное начало', exact=True)
        duration = section.get_by_label('Длительность, мин.', exact=True)
        step = section.get_by_label('Шаг начала, мин.', exact=True)
        run = section.get_by_role('button', name='Проверить время', exact=True)
        result = section.locator('#diagnose-result')
        near = section.get_by_role('list', name='Ближайшие доступные варианты', exact=True).get_by_role('listitem')

        def exact(d, t, s, code):
            day.fill(d)
            start.fill(t)
            duration.fill('30')
            step.fill(str(s))
            run.click()
            expect(result).to_be_visible()
            expect(result).to_have_attribute('data-status', code)
            expect(result).to_contain_text('Europe/Berlin')

        exact(MONDAY, '09:30', 30, 'busy')
        expect(near).to_have_count(3)
        expect(near.first).to_contain_text('10:00')
        expect(result).not_to_contain_text('08:30Z')
        exact(MONDAY, '10:45', 15, 'break')
        expect(near.first).to_contain_text('10:30')
        exact(MONDAY, '10:10', 30, 'off_grid')
        expect(near.first).to_contain_text('10:00')
        exact(MONDAY, '10:10', 5, 'available')
        expect(result).to_contain_text('+01:00')
        expect(near).to_have_count(0)
        exact('2026-10-29', '09:00', 30, 'outside_opening')
        expect(near).to_have_count(2)
        expect(near.first).to_contain_text('15:00')
        exact('2026-10-27', '10:00', 30, 'closed')
        expect(near).to_have_count(0)
        exact('2026-10-25', '02:00', 30, 'ambiguous_start')
        expect(near.nth(0)).to_contain_text('+02:00')
        expect(near.nth(1)).to_contain_text('+01:00')
        exact('2026-03-29', '02:00', 30, 'nonexistent_start')
        expect(shortlist).to_have_value(selection)
        assert not writes and file_mark(target) == mark

        exact(MONDAY, '10:00', 30, 'available')
        second = session.new_page()
        second.on('pageerror', lambda e: script_errors.append(str(e)))
        second.goto(address)
        second.get_by_role('button', name='Добавить занятость', exact=True).click()
        second.get_by_label('Начало со смещением', exact=True).fill('2026-10-26T10:00+01:00')
        second.get_by_label('Конец со смещением', exact=True).fill('2026-10-26T10:30+01:00')
        with second.expect_response(lambda r: r.url.endswith('/api/workspace') and r.request.method == 'PUT') as applied:
            second.get_by_role('button', name='Сохранить интервал', exact=True).click()
        assert applied.value.status == 200 and writes == [('PUT', '/api/workspace')]
        changed = file_mark(target)
        with page.expect_response(lambda r: r.url.endswith('/api/diagnose') and r.status == 409) as stale:
            run.click()
        assert stale.value.json()['error'] == 'stale'
        expect(result).to_be_hidden()
        expect(day).to_have_value(MONDAY)
        expect(start).to_have_value('10:00')
        expect(run).to_be_enabled()
        run.click()
        expect(result).to_have_attribute('data-status', 'busy')
        expect(near.first).to_contain_text('10:30')
        assert file_mark(target) == changed and request(port, '/api/state')['revision'] == 2
        assert not outside and not script_errors, (outside, script_errors)
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
        browser.close()
    assert file_mark(demo) == original


def main():
    with TemporaryDirectory(prefix='Slot Lab почему Chromium ') as tmp:
        browser_check(Path(tmp), os.environ.get('SL_CHROMIUM'))
    print('PASS: real 360 Chromium with English browser locale, busy/break/outside/grid and DST reasons, available recheck and safe nearest, no changes to shortlist/files, genuine two-tab stale guard then explicit new busy diagnosis')


if __name__ == '__main__':
    main()
