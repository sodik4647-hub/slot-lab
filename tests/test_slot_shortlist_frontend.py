"""Clipboard and selection races with the actual browser and local shortlist service."""

from time import monotonic

from test_slot_appointments_browser import SlotBrowser,expect
from test_slot_appointments_http import WED,kathmandu,persist,rules,work


class SlotShortlistFrontend(SlotBrowser):
    def prepare(self):
        persist(self,kathmandu())
        page=self.page();q=page.locator
        self.fill_suggestion(page,WED,duration=30,step=30)
        self.request_of(page,'/api/suggest','#preview-run')
        expect(q('.slot-pick')).to_have_count(6)
        q('.slot-pick').nth(0).check();q('.slot-pick').nth(1).check()
        self.request_of(page,'/api/shortlist','#shortlist-verify')
        expect(q('#shortlist-text')).to_be_visible()
        expect(q('#shortlist-copy')).to_be_enabled()
        return page

    def test_native_copy_and_delayed_other_selection_cannot_touch_clipboard(self):
        page=self.prepare();q=page.locator
        page.context.grant_permissions(['clipboard-read','clipboard-write'],origin=self.app.origin)
        page.bring_to_front()
        original=self.app.disk()
        page.evaluate("navigator.clipboard.writeText('SYNTHETIC_CLIPBOARD_UNCHANGED')")
        initial=q('#shortlist-text').input_value()
        intercepted=[]
        page.route('**/api/shortlist',lambda route:intercepted.append(route),times=1)
        q('#shortlist-copy').press('Enter')
        deadline=monotonic()+4
        while not intercepted and monotonic()<deadline:page.wait_for_timeout(10)
        self.assertEqual(len(intercepted),1)
        real=intercepted[0].fetch();self.assertEqual(real.status,200)
        self.assertEqual(real.json()['shortlist']['text'],initial)
        q('.slot-pick').nth(1).uncheck();q('.slot-pick').nth(2).check()
        expect(q('#shortlist-output')).to_be_hidden();expect(q('#shortlist-text')).to_have_value('')
        self.request_of(page,'/api/shortlist','#shortlist-verify')
        confirmed=q('#shortlist-text').input_value();self.assertNotEqual(initial,confirmed)
        from playwright.sync_api import Error as BrowserError
        try:intercepted[0].fulfill(response=real)
        except BrowserError:pass
        self.assertEqual(page.evaluate('navigator.clipboard.readText()'),'SYNTHETIC_CLIPBOARD_UNCHANGED')
        expect(q('#shortlist-text')).to_have_value(confirmed)
        self.request_of(page,'/api/shortlist','#shortlist-copy')
        expect(q('#shortlist-feedback')).to_contain_text('Проверенный текст скопирован')
        self.assertEqual(page.evaluate('navigator.clipboard.readText()'),confirmed)
        self.assertEqual(self.app.disk(),original)

    def test_unavailable_clipboard_falls_back_to_exact_focused_selected_readonly_text(self):
        page=self.prepare();q=page.locator
        page.context.add_init_script('''Object.defineProperty(navigator,'clipboard',{
          configurable:true,value:{writeText:async()=>{throw new DOMException('Denied in test','NotAllowedError');}}
        });''')
        page.reload(wait_until='domcontentloaded')
        expect(q('#workspace-zone')).to_be_enabled()
        self.fill_suggestion(page,WED,duration=30,step=30)
        self.request_of(page,'/api/suggest','#preview-run')
        q('.slot-pick').nth(0).check();q('.slot-pick').nth(1).check()
        self.request_of(page,'/api/shortlist','#shortlist-verify')
        ready=q('#shortlist-text').input_value();original=self.app.disk()
        self.request_of(page,'/api/shortlist','#shortlist-copy')
        expect(q('#shortlist-feedback')).to_contain_text('Автокопирование недоступно')
        expect(q('#shortlist-text')).to_be_focused();expect(q('#shortlist-text')).to_have_value(ready)
        self.assertEqual(q('#shortlist-text').evaluate('e=>[e.readOnly,e.selectionStart,e.selectionEnd]'),[True,0,len(ready)])
        self.assertEqual(self.app.disk(),original)
        self.width(page,360)

    def test_no_selection_controls_when_only_one_slot_exists(self):
        persist(self,rules('UTC',{3:work(('09:00','10:00'))}))
        page=self.page();q=page.locator
        self.fill_suggestion(page,WED,duration=60,step=60)
        self.request_of(page,'/api/suggest','#preview-run')
        expect(q('#slot-list > li')).to_have_count(1)
        expect(q('input.slot-pick')).to_have_count(0)
        expect(q('#shortlist-panel')).to_be_hidden()
        expect(q('#slot-export')).to_be_enabled()
