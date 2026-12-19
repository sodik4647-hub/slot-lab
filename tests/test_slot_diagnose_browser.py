"""Actual rendering and cross-tab requested time validation on synthetic plans."""
from urllib.parse import urlsplit

from test_slot_appointments_browser import SlotBrowser,expect
from test_slot_appointments_http import DATESS_CA,FRI,WED,kathmandu,persist,rules,work
from test_slot_diagnose_http import ROUTE


class SlotDiagnosisBrowserAcceptance(SlotBrowser):
    @staticmethod
    def fill(q,day,start,duration=30,step=30):
        q("#diagnose-date").fill(day);q("#diagnose-start").fill(start)
        q("#diagnose-duration").fill(str(duration));q("#diagnose-step").fill(str(step))

    def test_mobile_exact_reason_nearest_offsets_and_step_applies_to_requested_start(self):
        saved=persist(self,kathmandu()); checkpoint=self.app.disk()
        page=self.page(zone="America/Los_Angeles");q=page.locator
        watched=[]
        page.on("request",lambda req:watched.append(req.post_data_json) if urlsplit(req.url).path==ROUTE else None)
        self.fill(q,WED,"09:15")
        self.assertEqual(watched,[])
        first=self.request_of(page,ROUTE,"#diagnose-run")
        self.assertEqual(first.json()["diagnosis"]["status"],"off_grid")
        expect(q("#diagnose-result")).to_have_attribute("data-status","off_grid")
        expect(q("#diagnose-title")).to_be_focused()
        alternatives=q("#diagnose-options > li")
        expect(alternatives).to_have_count(3)
        expect(alternatives.nth(0)).to_contain_text("09:00")
        expect(alternatives.nth(1)).to_contain_text("09:30")
        expect(alternatives.nth(0)).to_contain_text("+05:45")
        self.photograph(page,"slot-lab-v3-mobile-diagnosis.png")
        q("#diagnose-step").fill("15")
        expect(q("#diagnose-result")).to_be_hidden()
        self.assertEqual(len(watched),1)
        again=self.request_of(page,ROUTE,"#diagnose-run")
        self.assertEqual((again.json()["diagnosis"]["status"],again.request.post_data_json["stepMinutes"]),("available",15))
        expect(q("#diagnose-result")).to_have_attribute("data-status","available")
        expect(q("#diagnose-summary")).to_contain_text("09:15")
        expect(q("#diagnose-summary")).to_contain_text("+05:45")
        expect(q("#diagnose-alternatives")).to_be_hidden()
        self.fill(q,FRI,"13:30")
        self.request_of(page,ROUTE,"#diagnose-run")
        expect(q("#diagnose-result")).to_have_attribute("data-status","closed")
        expect(q("#diagnose-alternatives")).to_be_hidden()
        q("#diagnose-clear").press("Enter")
        expect(q("#diagnose-result")).to_be_hidden()
        expect(q("#diagnose-date")).to_be_focused()
        self.assertEqual(len(watched),3)
        self.assertEqual(self.state(),saved)
        self.assertEqual(self.app.disk(),checkpoint)
        self.width(page,360)

    def test_browser_timezone_irrelevant_for_fold_gap_and_true_elapsed_duration(self):
        saved=persist(self,rules("Europe/Berlin",{7:work(("00:30","05:00"))})); checkpoint=self.app.disk()
        page=self.page(width=1366,zone="Asia/Kathmandu");q=page.locator
        for day,status,offset in ((DATESS_CA[0],"nonexistent_start","+02:00"),(DATESS_CA[1],"ambiguous_start","+01:00")):
            with self.subTest(day=day):
                self.fill(q,day,"02:15",duration=15,step=15)
                response=self.request_of(page,ROUTE,"#diagnose-run")
                self.assertEqual(response.json()["diagnosis"]["status"],status)
                expect(q("#diagnose-result")).to_have_attribute("data-status",status)
                expect(q("#diagnose-options > li")).to_have_count(3)
                for option in response.json()["diagnosis"]["nearest"]:
                    self.assertNotEqual(option["startTime"],"02:15")
                self.fill(q,day,"01:00",duration=120,step=30)
                self.request_of(page,ROUTE,"#diagnose-run")
                expect(q("#diagnose-result")).to_have_attribute("data-status","elapsed_mismatch")
                self.fill(q,day,"03:00")
                self.request_of(page,ROUTE,"#diagnose-run")
                expect(q("#diagnose-result")).to_have_attribute("data-status","available")
                expect(q("#diagnose-summary")).to_contain_text(offset)
        self.assertEqual(self.app.disk(),checkpoint)
        self.assertEqual(self.state(),saved)
        self.width(page,1366)

    def test_stale_analysis_in_real_second_tab_preserves_form_and_does_not_run_again(self):
        initial=persist(self,kathmandu())
        page=self.page();q=page.locator
        captured=[]
        page.on("request",lambda req:captured.append(req.post_data_json) if urlsplit(req.url).path==ROUTE else None)
        self.fill(q,WED,"10:00")
        before=self.request_of(page,ROUTE,"#diagnose-run")
        self.assertEqual(before.json()["diagnosis"]["status"],"busy")
        expect(q("#diagnose-options > li")).to_have_count(3)
        other=self.page(width=1366)
        other.locator("#workspace-zone").select_option("UTC")
        self.request_of(other,"/api/workspace","#weekly-save",verb="PUT")
        changed=self.state(); exact=self.app.disk()
        self.assertEqual(changed["revision"],initial["revision"]+1)
        obsolete=self.request_of(page,ROUTE,"#diagnose-run",status=409)
        self.assertNotIn("content-disposition",obsolete.headers)
        expect(q("#diagnose-result")).to_be_hidden()
        expect(q("#diagnose-feedback")).to_contain_text("проверьте начало заново")
        expect(q("#diagnose-date")).to_have_value(WED)
        expect(q("#diagnose-start")).to_have_value("10:00")
        expect(q("#diagnose-duration")).to_have_value("30")
        expect(q("#diagnose-step")).to_have_value("30")
        self.assertEqual(len(captured),2)
        fresh=self.request_of(page,ROUTE,"#diagnose-run")
        self.assertEqual((fresh.json()["diagnosis"]["zone"],fresh.json()["diagnosis"]["status"]),("UTC","available"))
        expect(q("#diagnose-result")).to_have_attribute("data-status","available")
        self.assertEqual(fresh.request.post_data_json["revision"],changed["revision"])
        self.assertEqual(len(captured),3)
        self.assertEqual(self.state(),changed)
        self.assertEqual(self.app.disk(),exact)

    def test_diagnosis_is_independent_of_existing_verified_shortlist_and_fails_local_invalid_time(self):
        saved=persist(self,kathmandu()); raw=self.app.disk()
        page=self.page(width=1366);q=page.locator
        self.fill_suggestion(page,WED)
        self.request_of(page,"/api/suggest","#preview-run")
        choices=q("#slot-list .slot-entry input.slot-pick")
        choices.nth(0).check();choices.nth(2).check()
        response=self.request_of(page,"/api/shortlist","#shortlist-verify")
        value=response.json()["shortlist"]["text"]
        expect(q("#shortlist-text")).to_have_value(value)
        self.fill(q,WED,"11:30")
        self.request_of(page,ROUTE,"#diagnose-run")
        expect(q("#diagnose-result")).to_have_attribute("data-status","break")
        expect(q("#shortlist-text")).to_have_value(value)
        expect(q("#shortlist-download")).to_be_enabled()
        invalid=[];page.on("request",lambda request:invalid.append(request.url) if urlsplit(request.url).path==ROUTE else None)
        self.fill(q,WED,"24:00")
        q("#diagnose-run").press("Enter")
        expect(q("#diagnose-feedback")).to_contain_text("24:00")
        expect(q("#diagnose-result")).to_be_hidden();self.assertEqual(invalid,[])
        expect(q("#shortlist-text")).to_have_value(value)
        self.assertEqual(self.app.disk(),raw)
        self.assertEqual(self.state(),saved)
