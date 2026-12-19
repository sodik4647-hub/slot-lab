"""Actual local selection across pages and two-tab shortlist export acceptance."""

from urllib.parse import urlsplit

from test_slot_appointments_browser import SlotBrowser,expect
from test_slot_appointments_http import WED,kathmandu,persist,rules,work
from test_slot_shortlist_http import ROUTE,pair


class SlotShortlistBrowser(SlotBrowser):
    @staticmethod
    def picks(q):
        return q("#slot-list .slot-entry input.slot-pick")

    def test_explicit_multpage_selection_and_exact_txt(self):
        state=persist(self,rules("UTC",{3:work(("00:00","04:00"))})); checkpoint=self.app.disk()
        page=self.page(); q=page.locator; requests=[]
        page.on("request",lambda r:requests.append(r.post_data_json) if urlsplit(r.url).path==ROUTE else None)
        self.fill_suggestion(page,WED,duration=5,step=5)
        view=self.request_of(page,"/api/suggest","#preview-run")
        slots=view.json()["suggestions"]["slots"]
        self.assertEqual(len(slots),48)
        options=self.picks(q)
        expect(options).to_have_count(20)
        expect(q("#shortlist-verify")).to_be_disabled()
        options.nth(1).press("Space")
        expect(options.nth(1)).to_be_checked()
        expect(q("#shortlist-verify")).to_be_disabled()
        q("#slot-next").press("Enter")
        expect(options.first).not_to_be_checked()
        options.nth(0).press("Space")
        options.nth(2).press("Space")
        self.assertEqual(requests,[])
        q("#slot-prev").press("Enter")
        expect(options.nth(1)).to_be_checked()
        expect(q("#shortlist-verify")).to_be_enabled()
        verified=self.request_of(page,ROUTE,"#shortlist-verify")
        result=verified.json()["shortlist"]
        self.assertEqual(verified.request.post_data_json["selected"],[pair(slots[k]) for k in (1,20,22)])
        self.assertEqual(result["slots"],[slots[k] for k in (1,20,22)])
        expect(q("#shortlist-output")).to_be_visible()
        expect(q("#shortlist-text")).to_have_value(result["text"])
        self.assertIn("не является бронированием",result["text"])
        self.assertNotIn(slots[19]["start"],result["text"])
        self.photograph(page,"slot-lab-shortlist-mobile.png")
        with page.expect_download() as downloaded:
            actual=self.request_of(page,ROUTE,"#shortlist-download")
        self.assertEqual(actual.request.post_data_json["format"],"text")
        self.assertEqual(downloaded.value.suggested_filename,"slot-lab-shortlist.txt")
        self.assertEqual(downloaded.value.path().read_bytes(),result["text"].encode())
        self.assertEqual(len(requests),2)
        q("#shortlist-clear").press("Enter")
        expect(q("#shortlist-output")).to_be_hidden()
        expect(q("#shortlist-verify")).to_be_disabled()
        expect(options.nth(1)).not_to_be_checked()
        self.assertEqual(self.state(),state)
        self.assertEqual(self.app.disk(),checkpoint)
        self.width(page,360)

    def test_stale_shortlist_download_after_second_tab_never_emits_and_requires_new_choice(self):
        initial=persist(self,kathmandu())
        page=self.page(); q=page.locator; downloads=[]
        page.on("download",lambda file:downloads.append(file.suggested_filename))
        self.fill_suggestion(page,WED)
        preview=self.request_of(page,"/api/suggest","#preview-run").json()["suggestions"]
        options=self.picks(q)
        expect(options).to_have_count(6)
        options.nth(0).check();options.nth(2).check()
        self.request_of(page,ROUTE,"#shortlist-verify")
        expect(q("#shortlist-download")).to_be_enabled()

        second=self.page(width=1366)
        opening=pair(preview["slots"][0])
        second.locator("#busy-open").press("Enter")
        expect(second.locator("#busy-dialog")).to_be_visible()
        second.locator("#busy-start").fill(opening["start"])
        second.locator("#busy-end").fill(opening["end"])
        self.request_of(second,"/api/workspace","#busy-save",verb="PUT")
        expect(second.locator("#busy-dialog")).to_be_hidden()
        latest=self.state(); disk=self.app.disk()
        self.assertEqual(latest["revision"],initial["revision"]+1)
        stale=self.request_of(page,ROUTE,"#shortlist-download",status=409)
        self.assertNotIn("content-disposition",stale.headers)
        expect(q("#shortlist-output")).to_be_hidden()
        expect(q("#shortlist-download")).to_be_disabled()
        expect(q("#preview-from")).to_have_value(WED)
        expect(q("#preview-duration")).to_have_value("30")
        self.assertEqual(downloads,[])
        fresh=self.request_of(page,"/api/suggest","#preview-run").json()["suggestions"]
        self.assertEqual(fresh["total"],5)
        self.assertNotIn(preview["slots"][0],fresh["slots"])
        expect(q("#shortlist-verify")).to_be_disabled()
        options.nth(0).check();options.nth(3).check()
        picked=self.request_of(page,ROUTE,"#shortlist-verify").json()["shortlist"]
        self.assertEqual(picked["slots"],[fresh["slots"][0],fresh["slots"][3]])
        with page.expect_download() as success:
            self.request_of(page,ROUTE,"#shortlist-download")
        self.assertEqual(success.value.suggested_filename,"slot-lab-shortlist.txt")
        self.assertEqual(success.value.path().read_text(encoding="utf-8"),picked["text"])
        self.assertEqual(downloads,["slot-lab-shortlist.txt"])
        self.assertEqual(self.app.disk(),disk)
        self.assertEqual(self.state(),latest)
        self.width(page,360)

    def test_changing_choice_invalidates_verified_copy_and_download(self):
        state=persist(self,kathmandu()); checkpoint=self.app.disk()
        page=self.page(width=1366); q=page.locator
        self.fill_suggestion(page,WED)
        full=self.request_of(page,"/api/suggest","#preview-run").json()["suggestions"]["slots"]
        options=self.picks(q)
        options.nth(0).check(); options.nth(1).check()
        first=self.request_of(page,ROUTE,"#shortlist-verify").json()["shortlist"]
        self.assertEqual(first["slots"],full[:2])
        expect(q("#shortlist-download")).to_be_enabled();expect(q("#shortlist-copy")).to_be_enabled()
        options.nth(1).uncheck()
        expect(q("#shortlist-download")).to_be_disabled();expect(q("#shortlist-copy")).to_be_disabled()
        expect(q("#shortlist-output")).to_be_hidden()
        options.nth(3).check()
        renewed=self.request_of(page,ROUTE,"#shortlist-verify").json()["shortlist"]
        self.assertEqual(renewed["slots"],[full[0],full[3]])
        self.assertNotIn(f'{full[1]["start"]} → {full[1]["end"]}',renewed["text"].splitlines())
        self.assertEqual(self.state(),state)
        self.assertEqual(self.app.disk(),checkpoint)
        self.width(page,1366)
