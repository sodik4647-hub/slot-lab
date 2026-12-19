"""Actual operator experience in Chromium, not a calendar integration."""
from __future__ import annotations

import csv
import io
import os
from pathlib import Path
import shutil
import unittest
from urllib.parse import urlsplit

from slot_qa_support import SlotAcceptance
from test_slot_appointments_http import DATESS_CA,FRI,THU,WED,kathmandu,persist,rules,work

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:
    expect=sync_playwright=None


class SlotBrowser(SlotAcceptance):
    @classmethod
    def setUpClass(cls):
        required=os.getenv("SL_REQUIRE_BROWSER")=="1"
        installed=os.getenv("SL_CHROMIUM") or next((p for app in ("chromium","chromium-browser","google-chrome") if (p:=shutil.which(app))),None)
        if sync_playwright is None:
            if required:raise RuntimeError("SL_REQUIRE_BROWSER=1 requires Playwright")
            raise unittest.SkipTest("Playwright is not installed")
        playwright=sync_playwright().start()
        cls.addClassCleanup(playwright.stop)
        failed=None
        for path in [installed] if os.getenv("SL_CHROMIUM") else list(dict.fromkeys([installed,None])):
            try:
                cls.browser=playwright.chromium.launch(executable_path=path,headless=True,args=[
                    "--disable-background-networking","--no-proxy-server",
                    "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1",
                ])
                cls.addClassCleanup(cls.browser.close)
                return
            except Exception as error:failed=error
        if required:raise RuntimeError("No matching Chromium") from failed
        raise unittest.SkipTest("Chromium executable unavailable")

    def page(self, *, width=360,zone="America/Los_Angeles",js=True):
        ctx=self.browser.new_context(viewport={"width":width,"height":820},locale="en-GB",timezone_id=zone,
            is_mobile=width<500,has_touch=width<500,accept_downloads=True,service_workers="block",java_script_enabled=js)
        self.addCleanup(ctx.close)
        expected_host=urlsplit(self.app.origin)
        off_origin=[]; errors=[]
        self.addCleanup(self.assertEqual,off_origin,[],"Page made an external request")
        self.addCleanup(self.assertEqual,errors,[],"Unhandled page error")
        def route(r):
            address=urlsplit(r.request.url)
            if (address.scheme,address.netloc)==(expected_host.scheme,expected_host.netloc):r.continue_()
            else:off_origin.append(r.request.url); r.abort()
        ctx.route("**/*",route)
        page=ctx.new_page(); page.on("pageerror",lambda e:errors.append(str(e)))
        page.set_default_timeout(7000)
        if js:
            with page.expect_response(lambda r:urlsplit(r.url).path=="/api/state") as loaded:
                page.goto(self.app.origin,wait_until="domcontentloaded")
            self.assertEqual(loaded.value.status,200)
            expect(page.locator("#workspace-zone")).to_be_enabled()
        else:page.goto(self.app.origin,wait_until="domcontentloaded")
        return page

    def request_of(self,page,route,control, *, verb="POST",status=200):
        with page.expect_response(lambda r:urlsplit(r.url).path==route and r.request.method==verb) as answer:
            page.locator(control).press("Enter")
        self.assertEqual(answer.value.status,status)
        return answer.value

    def fill_suggestion(self,page,date_from,date_to=None,duration=30,step=30):
        q=page.locator
        q("#preview-from").fill(date_from)
        q("#preview-to").fill(date_to or date_from)
        q("#preview-duration").fill(str(duration))
        q("#preview-step").fill(str(step))

    def width(self,page,expected):
        seen=page.evaluate("() => [innerWidth, document.documentElement.scrollWidth, document.body.scrollWidth]")
        self.assertEqual(seen[0],expected)
        self.assertLessEqual(max(seen[1:]),expected+1)

    def photograph(self,page,name):
        if out:=os.getenv("SL_SCREENSHOTS"):
            folder=Path(out);folder.mkdir(parents=True,exist_ok=True)
            page.screenshot(path=str(folder/name),full_page=True,animations="disabled")


class SlotBrowserAcceptance(SlotBrowser):
    def test_mobile_quarter_hour_zone_closed_replacement_and_export(self):
        saved=persist(self,kathmandu()); checkpoint=self.app.disk()
        page=self.page(); q=page.locator
        self.fill_suggestion(page,WED,FRI)
        view=self.request_of(page,"/api/suggest","#preview-run")
        payload=view.json()["suggestions"]
        expect(q("#preview-result")).to_be_visible()
        expect(q("#slot-list")).to_contain_text("09:30")
        expect(q("#slot-list")).to_contain_text("15:30")
        expect(q("#slot-list")).not_to_contain_text("13:15")
        expect(q("#slot-list")).to_contain_text("+05:45")
        self.assertEqual([x["count"] for x in payload["days"]],[6,2,0])
        self.assertEqual(payload["total"],8)
        self.photograph(page,"slot-lab-mobile-kathmandu.png")
        with page.expect_download() as downloaded:
            self.request_of(page,"/api/suggest","#slot-export")
        self.assertEqual(downloaded.value.suggested_filename,"slot-lab-suggestions.csv")
        text=downloaded.value.path().read_text(encoding="utf-8-sig")
        self.assertEqual(len(list(csv.DictReader(io.StringIO(text,newline="")))),8)
        expect(q("#slot-export")).to_be_enabled()
        q("#preview-duration").fill("45")
        expect(q("#preview-result")).to_be_hidden()
        expect(q("#slot-export")).to_be_disabled()
        self.assertEqual(self.state(),saved)
        self.assertEqual(self.app.disk(),checkpoint)
        self.width(page,360)

    def test_browser_timezone_does_not_change_fall_offsets_or_invent_repeat(self):
        saved=persist(self,rules("Europe/Berlin",{7:work(("00:30","05:00"))})); checkpoint=self.app.disk()
        page=self.page(width=1366,zone="Asia/Tokyo"); q=page.locator
        self.fill_suggestion(page,DATESS_CA[1])
        view=self.request_of(page,"/api/suggest","#preview-run")
        slots=view.json()["suggestions"]["slots"]
        self.assertEqual([x["startTime"] for x in slots],["00:30","01:00","03:00","03:30","04:00","04:30"])
        expect(q("#slot-list")).to_contain_text("+02:00")
        expect(q("#slot-list")).to_contain_text("+01:00")
        # No repeated 02:xx starts; time 02:xx never enters the tested candidate filter.
        expect(q("#slot-list")).not_to_contain_text("02:30")
        self.fill_suggestion(page,DATESS_CA[0],duration=120,step=30)
        view=self.request_of(page,"/api/suggest","#preview-run")
        self.assertEqual([x["startTime"] for x in view.json()["suggestions"]["slots"]],["03:00"])
        expect(q("#slot-list")).to_contain_text("03:00")
        self.assertEqual(self.app.disk(),checkpoint)
        self.assertEqual(self.state(),saved)
        self.width(page,1366)

    def test_stale_download_never_emits_a_file_and_preserves_input_for_explicit_preview(self):
        initial=persist(self,kathmandu())
        page=self.page(); q=page.locator; downloads=[]
        page.on("download",lambda file:downloads.append(file.suggested_filename))
        self.fill_suggestion(page,WED,THU)
        self.request_of(page,"/api/suggest","#preview-run")
        expect(q("#slot-export")).to_be_enabled()
        other=self.page(width=1366)
        other.locator("#workspace-zone").select_option("UTC")
        self.request_of(other,"/api/workspace","#weekly-save",verb="PUT")
        revised=self.state(); fixed=self.app.disk()
        self.assertEqual((revised["revision"],revised["zone"]),(initial["revision"]+1,"UTC"))
        denial=self.request_of(page,"/api/suggest","#slot-export",status=409)
        self.assertNotIn("content-disposition",denial.headers)
        expect(q("#preview-result")).to_be_hidden(); expect(q("#slot-export")).to_be_disabled()
        expect(q("#preview-from")).to_have_value(WED); expect(q("#preview-to")).to_have_value(THU)
        expect(q("#preview-duration")).to_have_value("30")
        self.assertEqual(downloads,[])
        update=self.request_of(page,"/api/suggest","#preview-run")
        self.assertEqual(update.json()["suggestions"]["zone"],"UTC")
        expect(q("#slot-export")).to_be_enabled()
        self.assertEqual(self.app.disk(),fixed)
        self.assertEqual(self.state(),revised)
