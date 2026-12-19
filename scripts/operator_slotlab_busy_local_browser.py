"""Local-time conversion in the real occupied-time form, with no silent writes."""

import os
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

from operator_slotlab_busy_local_check import FALL, MONDAY, SPRING
from operator_support import APP, cli, file_mark, request, server
from paper_studio import interval


def browser_check(folder, binary):
    source = APP / 'examples' / 'paper-studio-demo-backup.json'
    source_mark = file_mark(source)
    target = folder / 'Студия время Chromium.json'
    cli(folder, 'restore-backup', source, '--db', target)
    original = file_mark(target)

    with server(target) as port, sync_playwright() as pw:
        address = f'http://127.0.0.1:{port}'
        browser = pw.chromium.launch(executable_path=binary, headless=True, args=['--no-sandbox'])
        context = browser.new_context(locale='en-US', timezone_id='Pacific/Honolulu', viewport={'width': 360, 'height': 820})
        context.set_default_timeout(8_000)
        outside, writes, errors = [], [], []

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
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.goto(address)
        dialog = page.get_by_role('dialog', name='Новая занятость', exact=True)
        helper = dialog.locator('#busy-local-panel')
        start_field = helper.get_by_role('group', name='Местное начало', exact=True)
        end_field = helper.get_by_role('group', name='Местный конец', exact=True)
        start_day = start_field.get_by_label('Дата', exact=True)
        start_clock = start_field.get_by_label('Время', exact=True)
        end_day = end_field.get_by_label('Дата', exact=True)
        end_clock = end_field.get_by_label('Время', exact=True)
        check = helper.get_by_role('button', name='Проверить местное время', exact=True)
        apply = helper.get_by_role('button', name='Подставить начало и конец', exact=True)
        start_options = helper.locator('#busy-local-start-options').get_by_role('radio')
        end_options = helper.locator('#busy-local-end-options').get_by_role('radio')
        iso_start = dialog.get_by_label('Начало со смещением', exact=True)
        iso_end = dialog.get_by_label('Конец со смещением', exact=True)
        save = dialog.get_by_role('button', name='Сохранить интервал', exact=True)

        def open_helper():
            page.get_by_role('button', name='Добавить занятость', exact=True).click()
            dialog.get_by_text('Указать местные начало и конец', exact=True).click()
            expect(check).to_be_visible()

        def resolve(d, a, b, start_count, end_count, *, keyboard=False):
            start_day.fill(d)
            start_clock.fill(a)
            end_day.fill(d)
            end_clock.fill(b)
            if keyboard:
                end_clock.press('Enter')
                assert not writes and file_mark(target) == original
            with page.expect_response(lambda r: r.url.endswith('/api/busy/resolve') and r.status == 200):
                check.click()
            expect(start_options).to_have_count(start_count)
            expect(end_options).to_have_count(end_count)

        def saved():
            with page.expect_response(lambda r: r.url.endswith('/api/workspace') and r.request.method == 'PUT') as reply:
                save.click()
            assert reply.value.status == 200, reply.value.text()
            expect(dialog).to_be_hidden()

        open_helper()
        expect(helper).to_contain_text('Europe/Berlin')
        resolve(MONDAY, '13:15', '13:45', 1, 1, keyboard=True)
        expect(iso_start).to_have_value('')
        expect(iso_end).to_have_value('')
        start_options.first.check()
        end_options.first.check()
        apply.click()
        expect(iso_start).to_have_value('2026-10-26T13:15+01:00')
        expect(iso_end).to_have_value('2026-10-26T13:45+01:00')
        assert not writes and file_mark(target) == original
        saved()
        first_mark = file_mark(target)
        assert first_mark != original and writes == [('PUT', '/api/workspace')]
        actual = request(port, '/api/state')
        assert actual['revision'] == 2 and interval('2026-10-26T12:15Z', '2026-10-26T12:45Z') in actual['busy']

        open_helper()
        iso_start.fill('2026-03-29T04:00+02:00')
        iso_end.fill('2026-03-29T04:30+02:00')
        resolve(SPRING, '02:15', '03:15', 0, 1)
        expect(apply).to_be_disabled()
        expect(iso_start).to_have_value('2026-03-29T04:00+02:00')
        expect(iso_end).to_have_value('2026-03-29T04:30+02:00')
        assert file_mark(target) == first_mark and len(writes) == 1
        iso_start.fill('')
        iso_end.fill('')

        resolve(FALL, '02:15', '02:15', 2, 2)
        earlier = re.compile(r'\+02:00')
        later = re.compile(r'\+01:00')
        expect(apply).to_be_disabled()
        helper.locator('#busy-local-start-options').get_by_role('radio', name=later).check()
        helper.locator('#busy-local-end-options').get_by_role('radio', name=earlier).check()
        expect(apply).to_be_disabled()
        expect(iso_start).to_have_value('')
        expect(iso_end).to_have_value('')
        assert file_mark(target) == first_mark and len(writes) == 1

        helper.locator('#busy-local-start-options').get_by_role('radio', name=earlier).check()
        helper.locator('#busy-local-end-options').get_by_role('radio', name=later).check()
        apply.click()
        expect(iso_start).to_have_value('2026-10-25T02:15+02:00')
        expect(iso_end).to_have_value('2026-10-25T02:15+01:00')
        assert file_mark(target) == first_mark
        saved()
        after_fold = file_mark(target)
        assert after_fold != first_mark and len(writes) == 2
        final = request(port, '/api/state')
        assert final['revision'] == 3 and interval('2026-10-25T00:15Z', '2026-10-25T01:15Z') in final['busy']

        open_helper()
        resolve(MONDAY, '14:15', '14:45', 1, 1)
        start_options.first.check()
        end_options.first.check()
        expect(apply).to_be_enabled()
        second = context.new_page()
        second.on('pageerror', lambda e: errors.append(str(e)))
        second.goto(address)
        second.get_by_label('Часовой пояс', exact=True).select_option('UTC')
        with second.expect_response(lambda r: r.url.endswith('/api/workspace') and r.request.method == 'PUT') as reply:
            second.get_by_role('button', name='Сохранить правила', exact=True).click()
        assert reply.value.status == 200
        after_zone = file_mark(target)
        with page.expect_response(lambda r: r.url.endswith('/api/busy/resolve') and r.status == 409) as stale:
            apply.click()
        assert stale.value.json()['error'] == 'stale'
        expect(apply).to_be_hidden()
        expect(iso_start).to_have_value('')
        assert len(writes) == 3 and file_mark(target) == after_zone
        expect(check).to_be_enabled()
        resolve(MONDAY, '14:15', '14:45', 1, 1)
        expect(helper).to_contain_text('Сохранённый пояс: UTC')
        start_options.first.check()
        end_options.first.check()
        apply.click()
        expect(iso_start).to_have_value('2026-10-26T14:15+00:00')
        expect(iso_end).to_have_value('2026-10-26T14:45+00:00')
        assert len(writes) == 3 and file_mark(target) == after_zone
        current = request(port, '/api/state')
        assert current['revision'] == 4 and current['zone'] == 'UTC' and current['busy'] == final['busy']
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
        assert not outside and not errors, (outside, errors)
        browser.close()
    assert file_mark(source) == source_mark


def main():
    with TemporaryDirectory(prefix='Slot Lab местное время Chromium ') as tmp:
        browser_check(Path(tmp), os.environ.get('SL_CHROMIUM'))
    print('PASS: real Chromium 360 normal local conversion into ISO without write, spring gap, explicit repeated-hour radio choices and UTC order, exact writes only on save, stale helper after actual second-tab zone change')


if __name__ == '__main__':
    main()
