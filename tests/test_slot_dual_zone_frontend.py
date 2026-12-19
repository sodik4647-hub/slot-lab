"""Private V5 second-zone workflow through the actual browser and local server."""

from time import monotonic

from test_slot_appointments_browser import SlotBrowser,expect
from test_slot_appointments_http import DATESS_CA,persist,rules,work

FALL=DATESS_CA[1]
MON='2026-10-26'
LA='America/Los_Angeles'
ST='America/St_Johns'


class SlotComparisonFrontend(SlotBrowser):
    def shortlist_page(self,day=FALL):
        page=self.page(zone='America/Los_Angeles');q=page.locator
        self.fill_suggestion(page,day,duration=30,step=30)
        self.request_of(page,'/api/suggest','#preview-run')
        expect(q('.slot-pick').nth(2)).to_be_visible()
        for index in range(3):q('.slot-pick').nth(index).check()
        return page

    def verify_selected(self,page):
        answer=self.request_of(page,'/api/shortlist','#shortlist-verify')
        expect(page.locator('#shortlist-text')).to_have_value(answer.json()['shortlist']['text'])
        return answer

    def wait_route(self,page,pending):
        until=monotonic()+4
        while not pending and monotonic()<until:page.wait_for_timeout(10)
        self.assertEqual(len(pending),1)
        return pending[0]

    def test_default_bytes_omit_zone_then_two_real_calendar_dates_and_exact_txt(self):
        persist(self,rules('Europe/Berlin',{7:work(('00:30','05:00'))}))
        page=self.shortlist_page();q=page.locator;before=self.app.disk()
        legacy=self.verify_selected(page)
        payload=legacy.request.post_data_json;self.assertNotIn('comparisonZone',payload)
        self.assertNotIn('comparison',legacy.json()['shortlist'])
        expect(q('#shortlist-comparison')).to_be_hidden()
        q('#shortlist-comparison-zone').select_option(LA)
        expect(q('#shortlist-output')).to_be_hidden()
        expect(q('#shortlist-count')).to_have_text('Выбрано 3 из 5.')
        paired=self.verify_selected(page)
        self.assertEqual(paired.request.post_data_json['comparisonZone'],LA)
        found=paired.json()['shortlist']['comparison'];self.assertEqual(found['zone'],LA)
        expect(q('#shortlist-comparison')).to_be_visible()
        first=q('#shortlist-comparison-list li').first
        expect(first).to_contain_text('2026-10-25 00:30+02:00')
        expect(first).to_contain_text('2026-10-24 15:30-07:00')
        expect(first.locator('time')).to_have_count(4)
        with page.expect_download() as downloaded:
            self.request_of(page,'/api/shortlist','#shortlist-download')
        self.assertEqual(downloaded.value.suggested_filename,'slot-lab-shortlist.txt')
        self.assertEqual(downloaded.value.path().read_bytes(),paired.json()['shortlist']['text'].encode())
        q('#shortlist-comparison-zone').select_option('')
        expect(q('#shortlist-comparison')).to_be_hidden()
        restored=self.verify_selected(page)
        self.assertNotIn('comparisonZone',restored.request.post_data_json)
        self.assertEqual(restored.body(),legacy.body())
        self.assertEqual(self.app.disk(),before)
        self.width(page,360)

    def test_genuine_delayed_copy_and_txt_never_cross_zone_selection(self):
        persist(self,rules('Europe/Berlin',{7:work(('00:30','05:00'))}))
        page=self.shortlist_page();q=page.locator;before=self.app.disk()
        page.context.grant_permissions(['clipboard-read','clipboard-write'],origin=self.app.origin)
        page.bring_to_front();page.evaluate("navigator.clipboard.writeText('SYNTH_ZONES_INITIAL')")
        q('#shortlist-comparison-zone').select_option(LA)
        old_text=self.verify_selected(page).json()['shortlist']['text']
        pending=[]
        page.route('**/api/shortlist',lambda route:pending.append(route),times=1)
        q('#shortlist-copy').press('Enter')
        delayed=self.wait_route(page,pending);actual=delayed.fetch();self.assertEqual(actual.status,200)
        self.assertEqual(actual.json()['shortlist']['text'],old_text)
        q('#shortlist-comparison-zone').select_option(ST)
        expect(q('#shortlist-text')).to_have_value('');expect(q('#shortlist-download')).to_be_disabled()
        fresh=self.verify_selected(page).json()['shortlist']['text']
        self.assertIn(ST,fresh);self.assertNotIn(LA,fresh)
        from playwright.sync_api import Error as BrowserError
        try:delayed.fulfill(response=actual)
        except BrowserError:pass
        self.assertEqual(page.evaluate('navigator.clipboard.readText()'),'SYNTH_ZONES_INITIAL')
        self.request_of(page,'/api/shortlist','#shortlist-copy')
        expect(q('#shortlist-feedback')).to_contain_text('текст скопирован')
        self.assertEqual(page.evaluate('navigator.clipboard.readText()'),fresh)

        pending.clear();downloads=[]
        page.on('download',lambda dl:downloads.append(dl.suggested_filename))
        page.route('**/api/shortlist',lambda route:pending.append(route),times=1)
        q('#shortlist-download').press('Enter')
        old_file=self.wait_route(page,pending);answer=old_file.fetch();self.assertEqual(answer.status,200)
        self.assertIn(ST.encode(),answer.body())
        q('#shortlist-comparison-zone').select_option('')
        expect(q('#shortlist-comparison')).to_be_hidden()
        self.verify_selected(page)
        try:old_file.fulfill(response=answer)
        except BrowserError:pass
        self.assertEqual(downloads,[])
        self.assertEqual(self.app.disk(),before)

    def test_second_real_operator_stale_keeps_zone_and_reconciles_still_valid_picks(self):
        persist(self,rules('Europe/Berlin',{1:work(('09:00','13:00'))}))
        page=self.shortlist_page(MON);q=page.locator
        q('#shortlist-comparison-zone').select_option(LA)
        first=self.verify_selected(page).json()['shortlist'];origin=first['slots'][0]
        second=self.page();b=second.locator
        b('#busy-open').press('Enter');b('#busy-start').fill(origin['start']);b('#busy-end').fill(origin['end'])
        self.request_of(second,'/api/workspace','#busy-save',verb='PUT')
        expect(b('#busy-dialog')).to_be_hidden();before=self.app.disk()
        downloads=[];page.on('download',lambda dl:downloads.append(dl.suggested_filename))
        self.request_of(page,'/api/shortlist','#shortlist-download',status=409)
        expect(q('#preview-result')).to_be_hidden();self.assertEqual(downloads,[])
        expect(q('#preview-feedback')).to_contain_text('Правила изменились')
        self.request_of(page,'/api/suggest','#preview-run')
        expect(q('#shortlist-count')).to_have_text('Выбрано 2 из 5.')
        expect(q('#shortlist-comparison-zone')).to_have_value(LA)
        expect(q('#shortlist-output')).to_be_hidden()
        expect(q('#shortlist-feedback')).to_contain_text('больше недоступно: 1')
        resumed=self.verify_selected(page).json()['shortlist']
        self.assertEqual(resumed['slots'],first['slots'][1:])
        self.assertEqual(resumed['comparison']['zone'],LA)
        self.assertEqual(self.app.disk(),before)
