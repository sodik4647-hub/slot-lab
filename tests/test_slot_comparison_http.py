"""Independent optional remote-zone proof for an ordinary shortlist only."""
from datetime import timezone
from zoneinfo import ZoneInfo
from slot_qa_support import SlotAcceptance
from test_slot_appointments_http import DATESS_CA,WED,aware,kathmandu,offer,persist,rules,suggest,work
from test_slot_shortlist_http import ROUTE,pair,share

REMOTE="America/St_Johns"


def converted(source,zone):
    tz=ZoneInfo(zone)
    return {"sourceStart":source["start"],"sourceEnd":source["end"],
            "start":aware(source["start"]).astimezone(tz).isoformat(timespec="minutes"),
            "end":aware(source["end"]).astimezone(tz).isoformat(timespec="minutes")}


def line(item):
    return f"{item['start']} → {item['end']}"


class SlotComparisonHTTPAcceptance(SlotAcceptance):
    def test_exact_cross_date_both_offsets_and_separate_text_without_default_drift(self):
        state=persist(self,kathmandu()); rev=state["revision"]; actual=self.app.disk()
        scope=offer(WED); entries=suggest(self,scope)["suggestions"]["slots"]
        picked=[entries[0],entries[-1]]
        body={"revision":rev,**scope,"selected":[pair(picked[1]),pair(picked[0])]}
        original=self.app.api("POST",ROUTE,body); orig_text=self.app.api("POST",ROUTE,{**body,"format":"text"})
        optional=self.app.api("POST",ROUTE,{**body,"comparisonZone":REMOTE})
        self.assertEqual((original.status,optional.status,orig_text.status),(200,200,200))
        primary=original.json()["shortlist"]
        self.assertNotIn("comparison",primary)
        response=optional.json()["shortlist"]
        self.assertEqual(response["slots"],picked)
        self.assertEqual(response["zone"],"Asia/Kathmandu")
        self.assertEqual(response["count"],2)
        projected=[converted(x,REMOTE) for x in picked]
        self.assertEqual(response["comparison"],{"zone":REMOTE,"slots":projected})
        self.assertEqual((projected[0]["start"],projected[0]["end"]),("2026-01-06T23:45-03:30","2026-01-07T00:15-03:30"))
        lines=[f"Предлагаемое время: Asia/Kathmandu и {REMOTE}. Длительность: 30 мин."]
        for i,(source,dest) in enumerate(zip(picked,projected),1):
            lines.extend([f"{i}. Asia/Kathmandu: {line(source)}",f"   {REMOTE}: {line(dest)}"])
        lines.append("Выбор времени не является бронированием.")
        self.assertEqual([x for x in response["text"].splitlines() if x],lines)
        download=self.app.api("POST",ROUTE,{**body,"comparisonZone":REMOTE,"format":"text"})
        self.assertEqual(download.status,200)
        self.assertIn('filename="slot-lab-shortlist.txt"',download.headers["content-disposition"])
        self.assertEqual(download.body,response["text"].encode())
        self.assertNotIn(b"\r",download.body)
        self.assertNotIn(b"2026-01-07T05:15Z",download.body)
        self.assertEqual(self.app.api("POST",ROUTE,body).body,original.body)
        self.assertEqual(self.app.api("POST",ROUTE,{**body,"format":"text"}).body,orig_text.body)
        self.assertEqual(self.state(),state)
        self.assertEqual(self.app.disk(),actual)

    def test_region_dst_fold_maps_real_instants_with_both_offsets_and_no_choice(self):
        state=persist(self,rules("UTC",{7:work(("00:00","05:00"))})); unchanged=self.app.disk()
        day=DATESS_CA[1]; query=offer(day,duration=15,step=15)
        primary=suggest(self,query)["suggestions"]["slots"]
        lookup={row["startTime"]:row for row in primary}
        selected=[lookup["00:15"],lookup["01:15"]]
        reply=share(self,query,[pair(row) for row in reversed(selected)],comparisonZone="Europe/Berlin")
        output=reply["shortlist"]
        self.assertEqual(output["slots"],selected)
        self.assertEqual(output["comparison"]["slots"],[converted(x,"Europe/Berlin") for x in selected])
        self.assertEqual([v["start"] for v in output["comparison"]["slots"]],
                         [f"{day}T02:15+02:00",f"{day}T02:15+01:00"])
        for old,new in zip(selected,output["comparison"]["slots"]):
            self.assertEqual(aware(old["start"]).astimezone(timezone.utc),aware(new["start"]).astimezone(timezone.utc))
        self.assertEqual(len(output["comparison"]["slots"]),2)
        self.assertEqual(self.state(),state)
        self.assertEqual(self.app.disk(),unchanged)

    def test_remote_gap_crossing_changes_wall_length_but_not_elapsed_or_calendar_day(self):
        saved=persist(self,rules("UTC",{7:work(("00:00","06:00"))})); checkpoint=self.app.disk()
        spring=DATESS_CA[0]; query=offer(spring,duration=60,step=30)
        choices=suggest(self,query)["suggestions"]["slots"]
        first=next(row for row in choices if row["startTime"]=="00:30")
        last=next(row for row in choices if row["startTime"]=="01:30")
        view=share(self,query,[pair(first),pair(last)],comparisonZone="Europe/Berlin")["shortlist"]
        converted_slots=view["comparison"]["slots"]
        self.assertEqual(converted_slots,[converted(x,"Europe/Berlin") for x in (first,last)])
        self.assertEqual((converted_slots[0]["start"],converted_slots[0]["end"]),(f"{spring}T01:30+01:00",f"{spring}T03:30+02:00"))
        for slot in converted_slots:
            start=aware(slot["start"]).astimezone(timezone.utc);end=aware(slot["end"]).astimezone(timezone.utc)
            self.assertEqual((end-start).total_seconds(),3600)
        self.assertFalse(any(f"{spring}T02:" in item[field] for item in converted_slots for field in ("start","end")))
        self.assertEqual(self.state(),saved)
        self.assertEqual(self.app.disk(),checkpoint)

    def test_invalid_remote_values_and_stale_text_do_not_leak_or_write(self):
        old=persist(self,kathmandu()); rev=old["revision"]; checkpoint=self.app.disk()
        q=offer(WED); rows=suggest(self,q)["suggestions"]["slots"]; picked=[pair(row) for row in rows[:2]]
        for zone in (None,"","  ",False,10,"Asia/Kathmandu","Bogus/Timezone"," America/St_Johns","GMT+03:00"):
            with self.subTest(zone=zone):
                reply=self.app.api("POST",ROUTE,{"revision":rev,**q,"selected":picked,"comparisonZone":zone,"format":"text"})
                self.assertEqual(reply.status,400,reply.body)
                self.assertNotIn("content-disposition",reply.headers)
        self.assertEqual(self.app.disk(),checkpoint)
        later=persist(self,{**kathmandu(),"busy":[]}); frozen=self.app.disk()
        refused=self.app.api("POST",ROUTE,{"revision":rev,**q,"selected":picked,"comparisonZone":REMOTE,"format":"text"})
        self.assertEqual((refused.status,refused.json()["error"]),(409,"stale"))
        self.assertNotIn("content-disposition",refused.headers)
        fresh=suggest(self,q)["suggestions"]["slots"]
        renewed=share(self,q,[pair(x) for x in fresh[:2]],comparisonZone=REMOTE)["shortlist"]
        self.assertEqual(renewed["comparison"]["zone"],REMOTE)
        self.assertEqual(self.state(),later)
        self.assertEqual(self.app.disk(),frozen)
