"""Actual operator dual-zone shortlist preview, export and two-tab invalidation."""
import re
from urllib.parse import urlsplit

from test_slot_appointments_browser import SlotBrowser,expect
from test_slot_appointments_http import DATESS_CA,WED,kathmandu,persist,rules,work
from test_slot_comparison_http import REMOTE,converted
from test_slot_shortlist_http import ROUTE


class SlotComparisonBrowserAcceptance(SlotBrowser):
    @staticmethod
    def picks(q):
        return q("#slot-list .slot-entry input.slot-pick")

    def test_mobile_remote_previous_date_and_both_offsets_then_return_to_single_zone(self):
        state=persist(self,kathmandu()); checkpoint=self.app.disk()
        page=self.page(zone="America/Los_Angeles");q=page.locator; requests=[]
        page.on("request",lambda req:requests.append(req.post_data_json) if urlsplit(req.url).path==ROUTE else None)
        self.fill_suggestion(page,WED)
        suggested=self.request_of(page,"/api/suggest","#preview-run").json()["suggestions"]["slots"]
        options=self.picks(q)
        expect(options).to_have_count(6)
        options.nth(0).check();options.nth(5).check()
        first=self.request_of(page,ROUTE,"#shortlist-verify")
        self.assertNotIn("comparisonZone",first.request.post_data_json)
        old=first.json()["shortlist"]
        self.assertNotIn("comparison",old)
        expect(q("#shortlist-comparison")).to_be_hidden()
        zone=q("#shortlist-comparison-zone")
        zone.select_option(REMOTE)
        expect(q("#shortlist-output")).to_be_hidden()
        expect(q("#shortlist-download")).to_be_disabled()
        expect(options.nth(0)).to_be_checked();expect(options.nth(5)).to_be_checked()
        self.assertEqual(len(requests),1)
        dual=self.request_of(page,ROUTE,"#shortlist-verify")
        body=dual.json()["shortlist"]
        self.assertEqual(dual.request.post_data_json["comparisonZone"],REMOTE)
        self.assertEqual(body["slots"],[suggested[0],suggested[5]])
        target=q("#shortlist-comparison-list li.shortlist-comparison-row")
        expect(target).to_have_count(2)
        expect(target.first).to_contain_text("Asia/Kathmandu")
        expect(target.first).to_contain_text(REMOTE)
        expect(target.first).to_contain_text("2026-01-06")
        expect(target.first).to_contain_text("2026-01-07")
        expect(target.first).to_contain_text(re.compile(r"[-−]03:30"))
        expect(target.first).to_contain_text("+05:45")
        self.photograph(page,"slot-lab-v5-remote-zone-mobile.png")
        with page.expect_download() as downloaded:
            actual=self.request_of(page,ROUTE,"#shortlist-download")
        self.assertEqual(actual.request.post_data_json["comparisonZone"],REMOTE)
        self.assertEqual(downloaded.value.suggested_filename,"slot-lab-shortlist.txt")
        self.assertEqual(downloaded.value.path().read_bytes(),body["text"].encode())
        zone.select_option("")
        expect(q("#shortlist-output")).to_be_hidden()
        expect(q("#shortlist-download")).to_be_disabled()
        restored=self.request_of(page,ROUTE,"#shortlist-verify")
        self.assertNotIn("comparisonZone",restored.request.post_data_json)
        self.assertEqual(restored.body(),first.body())
        self.assertEqual(restored.json()["shortlist"],old)
        self.assertEqual(len(requests),4)
        self.assertEqual(self.state(),state)
        self.assertEqual(self.app.disk(),checkpoint)
        self.width(page,360)

    def test_actual_fold_comparison_shows_same_wall_time_with_two_distinct_offsets(self):
        state=persist(self,rules("UTC",{7:work(("00:00","05:00"))})); checkpoint=self.app.disk()
        page=self.page(width=1366,zone="Asia/Kathmandu");q=page.locator;day=DATESS_CA[1]
        self.fill_suggestion(page,day,duration=15,step=15)
        result=self.request_of(page,"/api/suggest","#preview-run").json()["suggestions"]["slots"]
        options=self.picks(q)
        options.nth(1).check();options.nth(5).check()
        q("#shortlist-comparison-zone").select_option("Europe/Berlin")
        checked=self.request_of(page,ROUTE,"#shortlist-verify").json()["shortlist"]
        self.assertEqual(checked["comparison"]["slots"],[converted(result[i],"Europe/Berlin") for i in (1,5)])
        rows=q("#shortlist-comparison-list li.shortlist-comparison-row")
        expect(rows).to_have_count(2)
        expect(rows.nth(0)).to_contain_text("02:15")
        expect(rows.nth(1)).to_contain_text("02:15")
        expect(rows.nth(0)).to_contain_text("+02:00")
        expect(rows.nth(1)).to_contain_text("+01:00")
        self.assertEqual(self.state(),state)
        self.assertEqual(self.app.disk(),checkpoint)
        self.width(page,1366)

    def test_second_tab_change_makes_dual_export_stale_and_refuses_file(self):
        frozen=persist(self,kathmandu()); checkpoint=self.app.disk()
        page=self.page();q=page.locator;downloads=[]
        page.on("download",lambda file:downloads.append(file.suggested_filename))
        self.fill_suggestion(page,WED);self.request_of(page,"/api/suggest","#preview-run")
        picks=self.picks(q)
        picks.nth(0).check();picks.nth(2).check()
        q("#shortlist-comparison-zone").select_option(REMOTE)
        self.request_of(page,ROUTE,"#shortlist-verify")
        expect(q("#shortlist-download")).to_be_enabled()
        self.assertEqual(self.app.disk(),checkpoint)
        other=self.page(width=1366); other.locator("#workspace-zone").select_option("UTC")
        self.request_of(other,"/api/workspace","#weekly-save",verb="PUT")
        latest=self.state();disk=self.app.disk()
        self.assertEqual(latest["revision"],frozen["revision"]+1)
        rejected=self.request_of(page,ROUTE,"#shortlist-download",status=409)
        self.assertNotIn("content-disposition",rejected.headers)
        self.assertEqual(rejected.request.post_data_json["comparisonZone"],REMOTE)
        expect(q("#shortlist-output")).to_be_hidden()
        expect(q("#shortlist-download")).to_be_disabled()
        expect(q("#preview-from")).to_have_value(WED)
        self.assertEqual(downloads,[])
        computed=self.request_of(page,"/api/suggest","#preview-run")
        self.assertEqual(computed.json()["suggestions"]["zone"],"UTC")
        expect(q("#shortlist-verify")).to_be_disabled()
        self.assertEqual(self.state(),latest)
        self.assertEqual(self.app.disk(),disk)
