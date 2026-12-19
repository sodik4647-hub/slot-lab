"""Private localhost checks of optional comparison without changing appointments."""
from datetime import datetime
import unittest

from slot_qa_support import SlotAcceptance,SlotProcess


def workspace(zone,day,start,end):
    return {"zone":zone,"weekly":{str(key):{"openings":[],"breaks":[]} for key in range(1,8)},
            "exceptions":[{"date":day,"openings":[{"start":start,"end":end}],"breaks":[]}],"busy":[]}


def row(start,end):
    return {"start":start,"end":end}


class SlotComparisonVersionAcceptance(SlotAcceptance):
    route="/api/shortlist"

    def require_zones(self,*names):
        zones=set(self.api("GET","/api/zones")["zones"])
        if not set(names)<=zones:
            self.skipTest("local IANA provider does not include required regional names")

    def seed(self,day,start,end):
        current=self.cas("PUT","/api/workspace",workspace("UTC",day,start,end),rev=0)
        scope={"revision":current["revision"],"fromDate":day,"durationMinutes":30,"stepMinutes":30}
        rows=self.api("POST","/api/suggest",scope)["suggestions"]["slots"]
        return current,{**scope,"selected":[row(item['start'],item['end']) for item in reversed(rows[:2])]}

    def test_selected_destination_fold_both_offsets_actual_order_and_exact_text(self):
        self.require_zones("Europe/Berlin")
        state,query=self.seed("2026-10-25","00:30","02:30")
        before=self.app.disk()
        base=self.api("POST",self.route,query)["shortlist"]
        payload={**query,"comparisonZone":"Europe/Berlin"}
        result=self.api("POST",self.route,payload)
        self.assertEqual(result["revision"],1)
        compared=result["shortlist"]
        self.assertEqual({key:value for key,value in compared.items() if key not in ("comparison","text")},
                         {key:value for key,value in base.items() if key!="text"})
        self.assertNotIn("comparison",base)
        self.assertEqual(compared["comparison"],{"zone":"Europe/Berlin","slots":[
            {"sourceStart":"2026-10-25T00:30+00:00","sourceEnd":"2026-10-25T01:00+00:00",
             "start":"2026-10-25T02:30+02:00","end":"2026-10-25T02:00+01:00"},
            {"sourceStart":"2026-10-25T01:00+00:00","sourceEnd":"2026-10-25T01:30+00:00",
             "start":"2026-10-25T02:00+01:00","end":"2026-10-25T02:30+01:00"},
        ]})
        for item in compared["comparison"]["slots"]:
            starting,ending=map(datetime.fromisoformat,(item["start"],item["end"]))
            self.assertEqual((ending-starting).total_seconds(),1800)
        exact=("Предлагаемое время: UTC и Europe/Berlin. Длительность: 30 мин.\n"
               "1. UTC: 2026-10-25T00:30+00:00 → 2026-10-25T01:00+00:00\n"
               "   Europe/Berlin: 2026-10-25T02:30+02:00 → 2026-10-25T02:00+01:00\n"
               "2. UTC: 2026-10-25T01:00+00:00 → 2026-10-25T01:30+00:00\n"
               "   Europe/Berlin: 2026-10-25T02:00+01:00 → 2026-10-25T02:30+01:00\n"
               "Выбор времени не является бронированием.\n")
        self.assertEqual(compared["text"],exact)
        download=self.app.api("POST",self.route,{**payload,"format":"text"})
        self.assertEqual(download.status,200)
        self.assertEqual(download.headers.get("content-disposition"),'attachment; filename="slot-lab-shortlist.txt"')
        self.assertEqual(download.body,exact.encode())
        self.assertEqual(self.state(),state)
        self.assertEqual(self.app.disk(),before)

    def test_comparison_zone_is_exact_optional_and_stale_refuses_any_attachment(self):
        self.require_zones("Europe/Berlin")
        day="2027-01-04"
        state,query=self.seed(day,"09:00","12:00")
        before=self.app.disk()
        for supplied in (None,"","UTC"," Europe/Berlin","Europe/Berlin ","+01:00","Studio/Unknown",123,False):
            with self.subTest(supplied=supplied):
                out=self.app.api("POST",self.route,{**query,"comparisonZone":supplied,"format":"text"})
                self.assertEqual((out.status,out.json()["error"]),(400,"invalid"))
                self.assertNotIn("content-disposition",out.headers)
                self.assertEqual(self.app.disk(),before)
        self.assertEqual(self.state(),state)
        peer=SlotProcess(self.folder/"Другой оператор"); peer.port=self.app.port
        changed=workspace("UTC",day,"09:00","12:00")
        changed["busy"]=[row("2027-01-04T09:00Z","2027-01-04T09:30Z")]
        updated=peer.api("PUT","/api/workspace",{"revision":1,**changed})
        self.assertEqual(updated.status,200)
        after=self.app.disk()
        stale=self.app.api("POST",self.route,{**query,"comparisonZone":"Europe/Berlin","format":"text"})
        self.assertEqual((stale.status,stale.json()["error"]),(409,"stale"))
        self.assertNotIn("content-disposition",stale.headers)
        self.assertNotIn("shortlist",stale.json())
        missing=self.app.api("POST",self.route,{**query,"revision":2,"comparisonZone":"Europe/Berlin","format":"text"})
        self.assertEqual((missing.status,missing.json()["error"]),(400,"invalid"))
        self.assertNotIn("content-disposition",missing.headers)
        self.assertEqual(self.app.disk(),after)

    def test_destination_calendar_may_cross_source_selection_ceiling_without_schema_change(self):
        self.require_zones("Pacific/Kiritimati")
        state,query=self.seed("2099-12-31","23:00","24:00")
        checkpoint=self.app.disk()
        payload={**query,"comparisonZone":"Pacific/Kiritimati"}
        first=self.app.api("POST",self.route,payload)
        self.assertEqual(first.status,200)
        selected=first.json()["shortlist"]["comparison"]["slots"]
        self.assertEqual(selected[-1],{"sourceStart":"2099-12-31T23:30+00:00","sourceEnd":"2100-01-01T00:00+00:00",
                                       "start":"2100-01-01T13:30+14:00","end":"2100-01-01T14:00+14:00"})
        self.assertEqual(self.app.disk(),checkpoint)
        self.assertEqual(self.app.stop(),0); self.app.start()
        self.assertEqual(self.state(),state)
        self.assertEqual(self.app.api("POST",self.route,payload).body,first.body)
        self.assertEqual(self.app.disk(),checkpoint)


if __name__=="__main__":
    unittest.main()
