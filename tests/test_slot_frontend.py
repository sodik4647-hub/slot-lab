"""Local-only UI writes and independent suggestion races through the real Slot Lab server."""

import csv
import io
from time import monotonic
from urllib.parse import urlsplit

from test_slot_appointments_browser import SlotBrowser,expect
from test_slot_appointments_http import persist,rules,work

MON='2026-10-26'
TUE='2026-10-27'


class SlotFrontend(SlotBrowser):
    def enter_interval(self, rows, start, end):
        rows.locator('.interval-start').fill(start)
        rows.locator('.interval-end').fill(end)

    def weekday(self,page,number,kind,start,end):
        scope=page.locator(f'.weekday-card[data-day="{number}"]')
        scope.locator(f'.weekday-add[data-kind="{kind}"]').press('Enter')
        row=scope.locator(f'.weekday-intervals[data-kind="{kind}"] .rule-interval').last
        expect(row.locator('.interval-start')).to_be_focused()
        self.enter_interval(row,start,end)
        return row

    def test_native_full_crud_week_date_busy_and_delete_cancel_without_writes(self):
        page=self.page();q=page.locator
        q('#workspace-zone').select_option('Europe/Berlin')
        self.weekday(page,1,'openings','09:00','17:00')
        self.weekday(page,1,'breaks','12:00','13:00')
        self.fill_suggestion(page,MON,duration=60,step=60)
        expect(q('#preview-run')).to_be_disabled()
        self.request_of(page,'/api/workspace','#weekly-save',verb='PUT')
        expect(q('#weekly-feedback')).to_contain_text('сохранены')
        expect(q('#preview-zone-note')).to_contain_text('Europe/Berlin')
        q('#busy-open').press('Enter')
        q('#busy-start').fill('2026-10-26T14:00+01:00');q('#busy-end').fill('2026-10-26T15:00+01:00')
        self.request_of(page,'/api/workspace','#busy-save',verb='PUT')
        expect(q('#busy-dialog')).to_be_hidden()
        expect(q('#busy-list')).to_contain_text('2026-10-26T13:00Z')
        saved=self.app.disk()
        self.request_of(page,'/api/suggest','#preview-run')
        expect(q('#slot-list > li')).to_have_count(6)
        expect(q('#slot-list')).not_to_contain_text('12:00–13:00')
        expect(q('#slot-list')).not_to_contain_text('14:00–15:00')
        expect(q('#slot-list')).to_contain_text('UTC+01:00')
        self.assertEqual(self.app.disk(),saved)

        q('#exception-open').press('Enter')
        q('#exception-date').fill(MON);q('#exception-closed').check()
        expect(q('#exception-segments')).to_be_hidden()
        self.request_of(page,'/api/workspace','#exception-save',verb='PUT')
        expect(q('#preview-result')).to_be_hidden()
        self.request_of(page,'/api/suggest','#preview-run');expect(q('#slot-empty')).to_be_visible()
        q('#exceptions-list .entry-action').press('Enter')
        expect(q('#exception-date')).to_be_disabled()
        q('#exception-closed').uncheck()
        if q('#exception-segments .rule-interval').count()==0:q('#exception-add-segment').press('Enter')
        self.enter_interval(q('#exception-segments .rule-interval').first,'11:00','13:00')
        q('#exception-add-break').press('Enter')
        self.enter_interval(q('#exception-breaks .rule-interval').first,'11:30','12:00')
        self.request_of(page,'/api/workspace','#exception-save',verb='PUT')
        self.request_of(page,'/api/suggest','#preview-run')
        expect(q('#slot-list > li')).to_have_count(1)
        expect(q('#slot-list')).to_contain_text('12:00–13:00')
        expect(q('#slot-list')).to_contain_text('Из часов исключения')

        q('#exceptions-list .entry-action').press('Enter')
        q('#exception-delete').press('Enter')
        expect(q('#delete-cancel')).to_be_focused()
        before=self.app.disk()
        page.keyboard.press('Escape')
        expect(q('#delete-dialog')).to_be_hidden();expect(q('#exception-dialog')).to_be_visible()
        expect(q('#exception-delete')).to_be_focused()
        self.assertEqual(self.app.disk(),before)
        q('#exception-delete').press('Enter')
        self.request_of(page,'/api/workspace','#delete-apply',verb='PUT')
        expect(q('#exception-dialog')).to_be_hidden();expect(q('#exceptions-empty')).to_be_visible()
        q('#busy-list .entry-action').press('Enter')
        expect(q('#busy-start')).to_have_value('2026-10-26T13:00Z')
        q('#busy-start').fill('2026-10-26T13:30Z')
        self.request_of(page,'/api/workspace','#busy-save',verb='PUT')
        expect(q('#busy-list')).to_contain_text('2026-10-26T13:30Z')
        q('#busy-list .entry-action').press('Enter');q('#busy-delete').press('Enter')
        self.request_of(page,'/api/workspace','#delete-apply',verb='PUT')
        expect(q('#busy-empty')).to_be_visible()
        self.request_of(page,'/api/suggest','#preview-run');expect(q('#slot-list > li')).to_have_count(7)
        final=self.state();self.assertEqual(final['exceptions'],[]);self.assertEqual(final['busy'],[])
        self.assertEqual(final['weekly']['1']['breaks'],[{'start':'12:00','end':'13:00'}])
        self.width(page,360)

    def test_two_browser_tabs_merge_only_untouched_rules_and_guard_explicit_reapply(self):
        persist(self,rules('UTC',{1:work(('09:00','10:00')),2:work(('10:00','11:00'))}))
        first=self.page();a=first.locator
        second=self.page();b=second.locator
        monday='.weekday-card[data-day="1"] .weekday-intervals[data-kind="openings"] .interval-end'
        tue='.weekday-card[data-day="2"] .weekday-intervals[data-kind="openings"] .interval-end'
        a(monday).fill('11:00');b(tue).fill('12:00')
        self.request_of(second,'/api/workspace','#weekly-save',verb='PUT')
        other=self.app.disk()
        self.request_of(first,'/api/workspace','#weekly-save',verb='PUT',status=409)
        expect(a(monday)).to_have_value('11:00');expect(a(tue)).to_have_value('12:00')
        expect(a('#weekly-feedback')).to_contain_text('Черновик сохранён')
        expect(a('#weekly-save')).to_be_focused()
        self.assertEqual(self.app.disk(),other)
        self.request_of(first,'/api/workspace','#weekly-save',verb='PUT')
        final=self.state()
        self.assertEqual(final['weekly']['1']['openings'][0]['end'],'11:00')
        self.assertEqual(final['weekly']['2']['openings'][0]['end'],'12:00')
        self.assertEqual(final['revision'],3)

    def test_genuine_csv_race_and_changed_dates_never_download_old_scope(self):
        persist(self,rules('Europe/Berlin',{1:work(('09:00','12:00')),2:work(('14:00','15:00'))}))
        page=self.page();q=page.locator
        self.fill_suggestion(page,MON,duration=60,step=60)
        self.request_of(page,'/api/suggest','#preview-run')
        expect(q('#preview-title')).to_be_focused()
        expect(q('#slot-list > li')).to_have_count(3)
        saved=self.app.disk();held=[];got=[]
        page.route('**/api/suggest',lambda route:held.append(route),times=1)
        page.on('download',lambda dl:got.append(dl.suggested_filename))
        q('#slot-export').press('Enter')
        deadline=monotonic()+4
        while not held and monotonic()<deadline:page.wait_for_timeout(10)
        self.assertEqual(len(held),1)
        pending=held[0].fetch();self.assertEqual(pending.status,200)
        self.assertEqual(held[0].request.post_data_json['fromDate'],MON)
        self.fill_suggestion(page,TUE,duration=30,step=30)
        expect(q('#preview-result')).to_be_hidden();expect(q('#slot-export')).to_be_disabled()
        self.request_of(page,'/api/suggest','#preview-run')
        expect(q('#slot-list > li')).to_have_count(2)
        from playwright.sync_api import Error as BrowserError
        try:held[0].fulfill(response=pending)
        except BrowserError:pass
        self.assertEqual(got,[])
        with page.expect_download() as downloaded:q('#slot-export').press('Enter')
        self.assertEqual(downloaded.value.suggested_filename,'slot-lab-suggestions.csv')
        rows=list(csv.DictReader(io.StringIO(downloaded.value.path().read_text(encoding='utf-8-sig'),newline='')))
        self.assertEqual([(row['date'],row['startTime']) for row in rows],[(TUE,'14:00'),(TUE,'14:30')])
        self.assertEqual(self.app.disk(),saved)
