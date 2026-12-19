"""Busy helper local-time proof, explicit field application and stale handling in Chromium."""

from time import monotonic

from test_slot_appointments_browser import SlotBrowser,expect
from test_slot_appointments_http import DATESS_CA,persist,rules

FALL=DATESS_CA[1]
SPRING=DATESS_CA[0]


class SlotBusyHelperFrontend(SlotBrowser):
    def helper(self,page):
        q=page.locator
        q('#busy-open').press('Enter');expect(q('#busy-dialog')).to_be_visible()
        q('#busy-local-summary').press('Enter')
        expect(q('#busy-local-start-date')).to_be_enabled()
        return q

    def fill_local(self,q,start_date,start_time,end_date,end_time):
        for field,value in [('start-date',start_date),('start-time',start_time),('end-date',end_date),('end-time',end_time)]:
            q('#busy-local-'+field).fill(value)

    def check_local(self,page,code=200):
        return self.request_of(page,'/api/busy/resolve','#busy-local-check',status=code)

    def click_choice(self,q,key,index):
        q(f'#busy-local-{key}-options input.busy-local-choice').nth(index).check()

    def test_explicit_fold_pair_end_after_start_and_advanced_save_only_write(self):
        persist(self,rules('Europe/Berlin',{}));page=self.page(zone='America/Los_Angeles');q=self.helper(page)
        origin=self.app.disk()
        self.fill_local(q,FALL,'02:15',FALL,'02:15')
        result=self.check_local(page).json()['resolution']
        self.assertEqual([[choice['offset'] for choice in result[k]['choices']] for k in ('start','end')],[['+02:00','+01:00']]*2)
        expect(q('#busy-local-title')).to_be_focused()
        expect(q('#busy-local-start-options')).to_have_attribute('data-status','ambiguous')
        expect(q('#busy-local-end-options')).to_have_attribute('data-status','ambiguous')
        expect(q('#busy-local-apply')).to_be_disabled()
        self.assertTrue(all(not radio.is_checked() for radio in q('input.busy-local-choice').all()))
        self.click_choice(q,'start',1);self.click_choice(q,'end',0)
        expect(q('#busy-local-apply')).to_be_disabled()
        expect(q('#busy-local-feedback')).to_contain_text('Конец должен быть позже начала по UTC')
        self.click_choice(q,'start',0)
        expect(q('#busy-local-apply')).to_be_disabled()
        self.click_choice(q,'end',1)
        expect(q('#busy-local-apply')).to_be_enabled()
        expect(q('#busy-start')).to_have_value('');expect(q('#busy-end')).to_have_value('')
        self.request_of(page,'/api/busy/resolve','#busy-local-apply')
        expect(q('#busy-start')).to_have_value(f'{FALL}T02:15+02:00')
        expect(q('#busy-end')).to_have_value(f'{FALL}T02:15+01:00')
        expect(q('#busy-start')).to_be_focused()
        self.assertEqual(self.app.disk(),origin)
        q('#busy-local-end-time').press('Enter')
        self.assertEqual(self.app.disk(),origin)
        expect(q('#busy-dialog')).to_be_visible()
        self.request_of(page,'/api/workspace','#busy-save',verb='PUT')
        expect(q('#busy-dialog')).to_be_hidden()
        self.assertEqual(self.state()['busy'],[{'start':f'{FALL}T00:15Z','end':f'{FALL}T01:15Z'}])
        q('#busy-open').press('Enter');expect(q('#busy-local-start-date')).to_be_hidden()
        q('#busy-start').fill('2026-10-26T13:00Z');q('#busy-end').fill('2026-10-26T13:30Z')
        self.request_of(page,'/api/workspace','#busy-save',verb='PUT')
        self.assertEqual(len(self.state()['busy']),2)
        self.width(page,360)

    def test_nonexistent_endpoint_preserves_manually_entered_iso_values(self):
        persist(self,rules('Europe/Berlin',{}));page=self.page();q=self.helper(page)
        q('#busy-start').fill('2026-03-29T08:30Z');q('#busy-end').fill('2026-03-29T09:00Z')
        origin=self.app.disk()
        self.fill_local(q,SPRING,'02:15',SPRING,'03:15')
        self.check_local(page)
        expect(q('#busy-local-start-options')).to_have_attribute('data-status','nonexistent')
        expect(q('#busy-local-end-options')).to_have_attribute('data-status','unique')
        expect(q('#busy-local-start-options input')).to_have_count(0)
        expect(q('#busy-local-end-options input')).to_have_count(1)
        self.click_choice(q,'end',0);expect(q('#busy-local-apply')).to_be_disabled()
        expect(q('#busy-start')).to_have_value('2026-03-29T08:30Z');expect(q('#busy-end')).to_have_value('2026-03-29T09:00Z')
        q('#busy-local-clear').press('Enter');expect(q('#busy-local-start-date')).to_be_focused()
        expect(q('#busy-local-result')).to_be_hidden()
        expect(q('#busy-start')).to_have_value('2026-03-29T08:30Z');expect(q('#busy-end')).to_have_value('2026-03-29T09:00Z')
        self.assertEqual(self.app.disk(),origin)

    def test_coalesced_reopen_and_actual_other_tab_zone_change_cut_off_old_apply(self):
        persist(self,rules('Europe/Berlin',{}));page=self.page();q=self.helper(page)
        second=self.page();b=second.locator
        self.fill_local(q,FALL,'02:15',FALL,'03:15')
        held=[]
        page.route('**/api/busy/resolve',lambda route:held.append(route),times=1)
        q('#busy-local-check').press('Enter')
        deadline=monotonic()+4
        while not held and monotonic()<deadline:page.wait_for_timeout(10)
        self.assertEqual(len(held),1)
        original=held[0].fetch();self.assertEqual(original.status,200)
        self.assertEqual(original.json()['resolution']['zone'],'Europe/Berlin')
        q('#busy-local-panel').evaluate('el=>{el.open=false;el.open=true;}')
        expect(q('#busy-local-check')).to_be_enabled();expect(q('#busy-local-result')).to_be_hidden()
        b('#workspace-zone').select_option('Asia/Kathmandu')
        self.request_of(second,'/api/workspace','#weekly-save',verb='PUT')
        self.check_local(page,409)
        expect(q('#busy-local-feedback')).to_contain_text('Даты и время сохранены')
        expect(q('#busy-start')).to_have_value('');expect(q('#busy-end')).to_have_value('')
        self.check_local(page)
        expect(q('#busy-local-zone')).to_contain_text('Asia/Kathmandu')
        expect(q('#busy-local-start-options')).to_have_attribute('data-status','unique')
        from playwright.sync_api import Error as BrowserError
        try:held[0].fulfill(response=original)
        except BrowserError:pass
        expect(q('#busy-local-start-options')).to_have_attribute('data-status','unique')
        self.click_choice(q,'start',0);self.click_choice(q,'end',0)
        expect(q('#busy-local-apply')).to_be_enabled()
        b('#workspace-zone').select_option('UTC')
        self.request_of(second,'/api/workspace','#weekly-save',verb='PUT')
        exact=self.app.disk()
        self.request_of(page,'/api/busy/resolve','#busy-local-apply',status=409)
        expect(q('#busy-local-result')).to_be_hidden();expect(q('#busy-local-check')).to_be_focused()
        expect(q('#busy-local-zone')).to_contain_text('UTC')
        expect(q('#busy-start')).to_have_value('');expect(q('#busy-end')).to_have_value('')
        expect(q('#busy-local-start-date')).to_have_value(FALL)
        expect(q('#busy-local-start-time')).to_have_value('02:15')
        self.assertEqual(self.app.disk(),exact)

    def test_normal_save_wins_over_delayed_helper_apply_without_changing_captured_fields(self):
        from slot_qa_support import ROOT
        persist(self,rules('UTC',{}))
        # Pause only the real PUT response after the real server commits. This keeps
        # one intentional browser interception and avoids dual-route driver races.
        self.app.stop()
        fixture=self.folder/'Response gate';fixture.mkdir()
        committed=self.folder/'put-committed';release=self.folder/'release-put'
        self.addCleanup(release.touch)
        (fixture/'server.py').write_text(
            f"import sys, time\nfrom pathlib import Path\nsys.path.insert(0, {str(ROOT)!r})\nimport server\n"
            "original=server.Handler._respond\n"
            "def paused(self,status,body,mime,extra=None):\n"
            "    if self.command=='PUT' and self.path=='/api/workspace' and status==200:\n"
            f"        Path({str(committed)!r}).touch(); until=time.monotonic()+7\n"
            f"        while not Path({str(release)!r}).exists() and time.monotonic()<until:time.sleep(.01)\n"
            "    return original(self,status,body,mime,extra)\n"
            "server.Handler._respond=paused\nraise SystemExit(server.main())\n",encoding='utf-8')
        self.app.source=fixture;self.app.start()
        page=self.page();q=self.helper(page)
        q('#busy-start').fill('2026-10-26T14:00Z');q('#busy-end').fill('2026-10-26T15:00Z')
        self.fill_local(q,'2026-10-26','09:00','2026-10-26','09:30')
        self.check_local(page);self.click_choice(q,'start',0);self.click_choice(q,'end',0)
        incoming=[]
        page.route('**/api/busy/resolve',lambda route:incoming.append(route),times=1)
        q('#busy-local-apply').press('Enter')
        deadline=monotonic()+4
        while not incoming and monotonic()<deadline:page.wait_for_timeout(10)
        self.assertEqual(len(incoming),1)
        genuine=incoming[0].fetch();self.assertEqual(genuine.status,200)
        try:
            q('#busy-save').press('Enter')
            deadline=monotonic()+4
            while not committed.exists() and monotonic()<deadline:page.wait_for_timeout(10)
            self.assertTrue(committed.exists(),'Normal Save did not reach the actual store')
            self.assertEqual(self.state()['busy'],[{'start':'2026-10-26T14:00Z','end':'2026-10-26T15:00Z'}])
            from playwright.sync_api import Error as BrowserError
            try:incoming[0].fulfill(response=genuine)
            except BrowserError:pass
            expect(q('#busy-local-result')).to_have_attribute('aria-busy','false')
            expect(q('#busy-start')).to_have_value('2026-10-26T14:00Z')
            expect(q('#busy-end')).to_have_value('2026-10-26T15:00Z')
        finally:release.touch()
        expect(q('#busy-dialog')).to_be_hidden()
        self.assertEqual(self.state()['busy'],[{'start':'2026-10-26T14:00Z','end':'2026-10-26T15:00Z'}])
