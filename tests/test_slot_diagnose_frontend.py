"""Read-only exact-start diagnoses and race guards through genuine Chromium/loopback."""
from time import monotonic

from test_slot_appointments_browser import SlotBrowser,expect
from test_slot_appointments_http import DATESS_CA,persist,rules,work

MON='2026-10-26'


class SlotDiagnosisFrontend(SlotBrowser):
    def enter(self,page,day,start,duration=30,step=30):
        q=page.locator
        q('#diagnose-date').fill(day);q('#diagnose-start').fill(start)
        q('#diagnose-duration').fill(str(duration));q('#diagnose-step').fill(str(step))

    def diagnose(self,page,expected=None,http=200):
        response=self.request_of(page,'/api/diagnose','#diagnose-run',status=http)
        if http==200:
            expect(page.locator('#diagnose-result')).to_have_attribute('data-status',expected)
            expect(page.locator('#diagnose-title')).to_be_focused()
            self.assertEqual(response.json()['diagnosis']['status'],expected)
        return response

    def wait_route(self,page,queue):
        deadline=monotonic()+4
        while not queue and monotonic()<deadline:page.wait_for_timeout(10)
        self.assertEqual(len(queue),1)
        return queue[0]

    def test_exact_status_dst_alternatives_and_existing_shortlist_remain_separate(self):
        persist(self,rules('Europe/Berlin',{1:work(('09:00','13:00'),breaks=(('11:00','12:00'),)),7:work(('00:30','05:00'))},busy=(
            {'start':'2026-10-26T09:12Z','end':'2026-10-26T09:27Z'},)))
        page=self.page(zone='America/Los_Angeles');q=page.locator
        self.fill_suggestion(page,MON,duration=30,step=30)
        self.request_of(page,'/api/suggest','#preview-run')
        q('.slot-pick').nth(0).check();q('.slot-pick').nth(1).check()
        self.request_of(page,'/api/shortlist','#shortlist-verify')
        shortlist=q('#shortlist-text').input_value();saved=self.app.disk()
        self.enter(page,MON,'09:10');self.diagnose(page,'off_grid')
        expect(q('#diagnose-options > li')).to_have_count(3)
        expect(q('#diagnose-options button')).to_have_count(0)
        q('#diagnose-step').fill('5');expect(q('#diagnose-result')).to_be_hidden()
        self.diagnose(page,'available')
        expect(q('#diagnose-summary')).to_contain_text('UTC+01:00')
        expect(q('#diagnose-alternatives')).to_be_hidden()
        self.enter(page,MON,'10:00');self.diagnose(page,'busy')
        expect(q('#diagnose-title')).to_contain_text('занятость')
        expect(q('#diagnose-result')).not_to_contain_text('09:12Z')
        self.enter(page,DATESS_CA[1],'02:00');self.diagnose(page,'ambiguous_start')
        expect(q('#diagnose-options > li')).to_have_count(3)
        self.enter(page,DATESS_CA[0],'02:00');self.diagnose(page,'nonexistent_start')
        expect(q('#shortlist-text')).to_have_value(shortlist)
        expect(q('#shortlist-copy')).to_be_enabled()
        q('#diagnose-clear').press('Enter')
        expect(q('#diagnose-result')).to_be_hidden();expect(q('#diagnose-date')).to_be_focused()
        expect(q('#shortlist-text')).to_have_value(shortlist)
        self.assertEqual(self.app.disk(),saved)
        self.width(page,360)

    def test_delayed_valid_old_zone_cannot_reappear_after_draft_and_actual_save(self):
        persist(self,rules('Europe/Berlin',{1:work(('09:00','11:00'))}))
        page=self.page();q=page.locator
        self.enter(page,MON,'09:30')
        queue=[]
        page.route('**/api/diagnose',lambda route:queue.append(route),times=1)
        q('#diagnose-run').press('Enter')
        intercepted=self.wait_route(page,queue)
        delayed=intercepted.fetch();self.assertEqual(delayed.status,200)
        self.assertEqual(delayed.json()['diagnosis']['zone'],'Europe/Berlin')
        q('#workspace-zone').select_option('Asia/Kathmandu')
        expect(q('#diagnose-result')).to_be_hidden();expect(q('#diagnose-run')).to_be_disabled()
        self.request_of(page,'/api/workspace','#weekly-save',verb='PUT')
        expect(q('#diagnose-date')).to_have_value(MON);expect(q('#diagnose-start')).to_have_value('09:30')
        new=self.app.disk()
        self.diagnose(page,'available')
        expect(q('#diagnose-summary')).to_contain_text('UTC+05:45')
        from playwright.sync_api import Error as BrowserError
        try:intercepted.fulfill(response=delayed)
        except BrowserError:pass
        expect(q('#diagnose-summary')).not_to_contain_text('Europe/Berlin')
        expect(q('#diagnose-title')).to_be_focused()
        self.assertEqual(self.app.disk(),new)

    def test_second_actual_browser_write_stales_same_scope_without_auto_diagnose(self):
        persist(self,rules('UTC',{1:work(('09:00','12:00'))}))
        first=self.page();a=first.locator
        second=self.page();b=second.locator
        self.enter(first,MON,'09:30')
        self.diagnose(first,'available')
        b('#busy-open').press('Enter')
        b('#busy-start').fill('2026-10-26T09:30Z');b('#busy-end').fill('2026-10-26T10:00Z')
        self.request_of(second,'/api/workspace','#busy-save',verb='PUT')
        expect(b('#busy-dialog')).to_be_hidden()
        exact=self.app.disk();old=[]
        first.route('**/api/state',lambda route:old.append(route),times=1)
        self.diagnose(first,http=409)
        expect(a('#diagnose-result')).to_be_hidden()
        held=self.wait_route(first,old);prior=held.fetch();self.assertEqual(prior.status,200)
        a('#diagnose-start').fill('10:30');a('#diagnose-start').fill('09:30')
        self.diagnose(first,http=409)
        expect(a('#diagnose-feedback')).to_contain_text('Дата и время сохранены')
        expect(a('#diagnose-run')).to_be_focused()
        expect(a('#diagnose-date')).to_have_value(MON);expect(a('#diagnose-start')).to_have_value('09:30')
        self.diagnose(first,'busy')
        from playwright.sync_api import Error as BrowserError
        try:held.fulfill(response=prior)
        except BrowserError:pass
        expect(a('#diagnose-result')).to_have_attribute('data-status','busy')
        expect(a('#diagnose-title')).to_be_focused()
        self.assertEqual(self.app.disk(),exact)
