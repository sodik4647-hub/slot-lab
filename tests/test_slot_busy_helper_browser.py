"""Actual operator-only local helper filling existing ISO fields before separate save."""
from urllib.parse import urlsplit

from test_slot_appointments_browser import SlotBrowser,expect
from test_slot_appointments_http import DATESS_CA,WED,persist,rules,work
from test_slot_busy_helper_http import ROUTE


class SlotBusyHelperBrowser(SlotBrowser):
    @staticmethod
    def open(q):
        q("#busy-open").press("Enter")
        expect(q("#busy-dialog")).to_be_visible()
        q("#busy-local-summary").press("Enter")
        expect(q("#busy-local-start-date")).to_be_visible()

    @staticmethod
    def fill(q,day,start,end,day_end=None):
        q("#busy-local-start-date").fill(day)
        q("#busy-local-end-date").fill(day_end or day)
        q("#busy-local-start-time").fill(start)
        q("#busy-local-end-time").fill(end)

    @staticmethod
    def radio(q,key):
        return q(f"#busy-local-{key}-options input.busy-local-choice")

    def test_mobile_fold_explicit_pair_only_populates_then_separate_save_once(self):
        plan=persist(self,rules("Europe/Berlin",{7:work(("00:30","05:00"))})); checkpoint=self.app.disk()
        page=self.page(zone="America/Los_Angeles");q=page.locator; posted=[]
        page.on("request",lambda r:posted.append((r.method,urlsplit(r.url).path)) if urlsplit(r.url).path in (ROUTE,"/api/workspace") else None)
        self.open(q);day=DATESS_CA[1]; self.fill(q,day,"02:15","02:15")
        matched=self.request_of(page,ROUTE,"#busy-local-check")
        self.assertEqual(matched.json()["resolution"]["zone"],"Europe/Berlin")
        expect(q("#busy-local-title")).to_be_focused()
        for key in ("start","end"):
            expect(q(f"#busy-local-{key}-options")).to_have_attribute("data-status","ambiguous")
            radios=self.radio(q,key)
            expect(radios).to_have_count(2)
            expect(radios.nth(0)).not_to_be_checked()
            expect(radios.nth(1)).not_to_be_checked()
            expect(radios.nth(0)).to_have_attribute("aria-label",f'{"Начало" if key=="start" else "Конец"}: Первое вхождение · {day}T02:15+02:00, UTC+02:00')
        self.radio(q,"start").nth(1).check()
        self.radio(q,"end").nth(0).check()
        expect(q("#busy-local-apply")).to_be_disabled()
        expect(q("#busy-local-feedback")).to_contain_text("позже начала")
        self.radio(q,"start").nth(0).check()
        expect(q("#busy-local-apply")).to_be_disabled() # same chosen instant
        self.radio(q,"end").nth(1).check()
        expect(q("#busy-local-apply")).to_be_enabled()
        expect(q("#busy-start")).to_have_value("");expect(q("#busy-end")).to_have_value("")
        self.assertEqual(posted,[("POST",ROUTE)])
        self.assertEqual(self.app.disk(),checkpoint)
        self.photograph(page,"slot-lab-v4-fold-helper-mobile.png")
        self.request_of(page,ROUTE,"#busy-local-apply")
        expect(q("#busy-start")).to_have_value(f"{day}T02:15+02:00")
        expect(q("#busy-end")).to_have_value(f"{day}T02:15+01:00")
        expect(q("#busy-start")).to_be_focused()
        self.assertEqual(self.app.disk(),checkpoint)
        self.assertEqual(self.state(),plan)
        answer=self.request_of(page,"/api/workspace","#busy-save",verb="PUT")
        expect(q("#busy-dialog")).to_be_hidden()
        actual=answer.json()
        self.assertEqual(actual["revision"],plan["revision"]+1)
        self.assertEqual(actual["busy"],[{"start":f"{day}T00:15Z","end":f"{day}T01:15Z"}])
        self.assertEqual(posted,[("POST",ROUTE),("POST",ROUTE),("PUT","/api/workspace")])
        self.width(page,360)

    def test_gap_cannot_fill_and_clear_does_not_change_manually_entered_times(self):
        current=persist(self,rules("Europe/Berlin",{7:work(("00:00","24:00"))})); raw=self.app.disk()
        page=self.page(width=1366,zone="Asia/Kathmandu");q=page.locator;self.open(q)
        known=DATESS_CA[0]
        q("#busy-start").fill(f"{known}T01:00+01:00")
        q("#busy-end").fill(f"{known}T01:45+01:00")
        self.fill(q,known,"02:15","03:15")
        self.request_of(page,ROUTE,"#busy-local-check")
        expect(q("#busy-local-start-options")).to_have_attribute("data-status","nonexistent")
        expect(q("#busy-local-end-options")).to_have_attribute("data-status","unique")
        expect(self.radio(q,"start")).to_have_count(0)
        self.radio(q,"end").first.check()
        expect(q("#busy-local-apply")).to_be_disabled()
        expect(q("#busy-start")).to_have_value(f"{known}T01:00+01:00")
        expect(q("#busy-end")).to_have_value(f"{known}T01:45+01:00")
        q("#busy-local-clear").press("Enter")
        expect(q("#busy-local-result")).to_be_hidden()
        expect(q("#busy-start")).to_have_value(f"{known}T01:00+01:00")
        q("#busy-close").press("Enter")
        expect(q("#busy-dialog")).to_be_hidden()
        self.assertEqual(self.state(),current)
        self.assertEqual(self.app.disk(),raw)
        self.width(page,1366)

    def test_remote_zone_edit_does_not_populate_old_offset_or_discard_manual_draft(self):
        prior=persist(self,rules("Asia/Kathmandu",{3:work(("08:00","11:00"))}))
        page=self.page();q=page.locator;self.open(q)
        q("#busy-start").fill(f"{WED}T08:30+05:45")
        q("#busy-end").fill(f"{WED}T09:00+05:45")
        self.fill(q,WED,"09:00","10:00")
        probe=self.request_of(page,ROUTE,"#busy-local-check")
        self.assertEqual(probe.json()["resolution"]["zone"],"Asia/Kathmandu")
        self.radio(q,"start").first.check(); self.radio(q,"end").first.check()
        expect(q("#busy-local-apply")).to_be_enabled()
        other=self.page(width=1366);other.locator("#workspace-zone").select_option("UTC")
        self.request_of(other,"/api/workspace","#weekly-save",verb="PUT")
        latest=self.state();disk=self.app.disk()
        self.assertEqual((latest["zone"],latest["revision"]),("UTC",prior["revision"]+1))
        failure=self.request_of(page,ROUTE,"#busy-local-apply",status=409)
        self.assertEqual(failure.json()["error"],"stale")
        expect(q("#busy-local-feedback")).to_contain_text("ISO-поля не менялись")
        expect(q("#busy-local-result")).to_be_hidden()
        expect(q("#busy-start")).to_have_value(f"{WED}T08:30+05:45")
        expect(q("#busy-end")).to_have_value(f"{WED}T09:00+05:45")
        expect(q("#busy-local-start-date")).to_have_value(WED)
        expect(q("#busy-local-start-time")).to_have_value("09:00")
        expect(q("#busy-local-end-time")).to_have_value("10:00")
        refreshed=self.request_of(page,ROUTE,"#busy-local-check")
        self.assertEqual(refreshed.json()["resolution"]["zone"],"UTC")
        self.radio(q,"start").first.check();self.radio(q,"end").first.check()
        self.request_of(page,ROUTE,"#busy-local-apply")
        expect(q("#busy-start")).to_have_value(f"{WED}T09:00+00:00")
        expect(q("#busy-end")).to_have_value(f"{WED}T10:00+00:00")
        expect(q("#busy-dialog")).to_be_visible()
        self.assertEqual(self.state(),latest)
        self.assertEqual(self.app.disk(),disk)
        self.width(page,360)

    def test_delayed_apply_after_cancel_cannot_overwrite_a_different_busy_draft(self):
        plan=persist(self,rules("Asia/Kathmandu",{3:work(("08:00","12:00"))})); checkpoint=self.app.disk()
        page=self.page();q=page.locator;self.open(q);self.fill(q,WED,"09:00","10:00")
        self.request_of(page,ROUTE,"#busy-local-check")
        self.radio(q,"start").first.check(); self.radio(q,"end").first.check()
        # Real local response, deliberately delivered after the browser closed its editor.
        page.evaluate("""() => {
          const fetchNow=window.fetch.bind(window);
          window.fetch=(url,options={})=>{
            if(new URL(url,location.href).pathname!='/api/busy/resolve')return fetchNow(url,options);
            window.fetch=fetchNow;
            const {signal,...transport}=options;
            return fetchNow(url,transport).then(async response=>{
              const payload=await response.text();
              document.documentElement.dataset.slotWait=String(response.status);
              return new Promise(resolve=>{
                window.releaseSlotApply=()=>{
                  document.documentElement.dataset.slotReleased=String(signal.aborted);
                  resolve(new Response(payload,{status:response.status,headers:response.headers}));
                };
              });
            });
          };
        }""")
        q("#busy-local-apply").press("Enter")
        expect(q("html")).to_have_attribute("data-slot-wait","200")
        q("#busy-close").press("Enter")
        expect(q("#busy-dialog")).to_be_hidden()
        q("#busy-open").press("Enter")
        expect(q("#busy-dialog")).to_be_visible()
        q("#busy-start").fill(f"{WED}T11:00+05:45")
        q("#busy-end").fill(f"{WED}T11:30+05:45")
        page.evaluate("""() => {
           window.releaseSlotApply();
           return new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
        }""")
        expect(q("html")).to_have_attribute("data-slot-released","true")
        expect(q("#busy-start")).to_have_value(f"{WED}T11:00+05:45")
        expect(q("#busy-end")).to_have_value(f"{WED}T11:30+05:45")
        expect(q("#busy-local-result")).to_be_hidden()
        self.assertEqual(self.state(),plan)
        self.assertEqual(self.app.disk(),checkpoint)
