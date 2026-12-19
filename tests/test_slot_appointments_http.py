"""Normal operator and timezone acceptance against the real Slot Lab runtime."""

import csv
from datetime import datetime,timezone
import io
import json
from zoneinfo import ZoneInfo
from slot_qa_support import SlotAcceptance,SlotProcess

WED="2026-01-07"; THU="2026-01-08"; FRI="2026-01-09"
DATESS_CA=("2026-03-29","2026-10-25")


def segment(a,b):
    return {"start":a,"end":b}


def work(*spans,breaks=()):
    return {"openings":[segment(*p) for p in spans],"breaks":[segment(*p) for p in breaks]}


def rules(zone,days,exceptions=(),busy=()):
    return {"zone":zone,"weekly":{str(i):days.get(i,work()) for i in range(1,8)},"exceptions":list(exceptions),"busy":list(busy)}


def kathmandu():
    return rules("Asia/Kathmandu",{
        3:work(("09:00","13:00"),("23:00","24:00"),breaks=(("11:30","12:00"),)),
        4:work(("08:00","09:00")),
        5:work(("13:15","14:15")),
    },(
        {"date":THU,**work(("15:00","16:00"))},
        {"date":FRI,**work()},
    ),(
        segment("2026-01-07T10:00+05:45","2026-01-07T05:15Z"),
        segment("2026-01-07T05:15Z","2026-01-07T11:30+05:45"),
        segment("2026-01-08T00:00+05:45","2026-01-08T00:30+05:45"),
    ))


def persist(test,payload,rev=None,expect=200):
    return test.cas("PUT","/api/workspace",payload,rev=rev,expect=expect)


def offer(from_date=WED,to_date=None,duration=30,step=30,**changes):
    return {"fromDate":from_date,**({"toDate":to_date} if to_date is not None else {}),
            "durationMinutes":duration,**({"stepMinutes":step} if step is not None else {}),**changes}


def suggest(test,request=None,rev=None,expect=200):
    return test.cas("POST","/api/suggest",offer() if request is None else request,rev=rev,expect=expect)


def aware(iso):
    date=datetime.fromisoformat(iso.replace("Z","+00:00"))
    if date.tzinfo is None:raise AssertionError(iso)
    return date


def expect_slot(test,row,zone,day,local,offset,minutes):
    t1=aware(row["start"]); t2=aware(row["end"])
    test.assertEqual(row["date"],day)
    test.assertEqual(row["startTime"],local)
    test.assertEqual(t1.astimezone(ZoneInfo(zone)).isoformat(),f"{day}T{local}:00{offset}")
    test.assertEqual((t2.astimezone(timezone.utc)-t1.astimezone(timezone.utc)).total_seconds(),60*minutes)


class SlotHTTPAcceptance(SlotAcceptance):
    def test_quarter_hour_zone_touching_busy_and_full_date_exceptions(self):
        saved=persist(self,kathmandu()); checkpoint=self.app.disk()
        self.assertEqual((saved["zone"],saved["schema"]),("Asia/Kathmandu",1))
        self.assertTrue(all(aware(x["start"]).utcoffset().total_seconds()==0 for x in saved["busy"]))
        view=suggest(self,offer(WED,FRI))
        self.assertEqual(view["revision"],saved["revision"])
        output=view["suggestions"]
        self.assertEqual((output["zone"],output["fromDate"],output["toDate"],output["durationMinutes"],output["stepMinutes"]),
                         ("Asia/Kathmandu",WED,FRI,30,30))
        expected=[(WED,t) for t in ("09:00","09:30","12:00","12:30","23:00","23:30")]+[(THU,t) for t in ("15:00","15:30")]
        self.assertEqual([(x["date"],x["startTime"]) for x in output["slots"]],expected)
        for row,(day,time) in zip(output["slots"],expected):
            expect_slot(self,row,"Asia/Kathmandu",day,time,"+05:45",30)
        t2=aware(output["slots"][5]["end"]).astimezone(ZoneInfo("Asia/Kathmandu"))
        self.assertEqual(t2.isoformat(),"2026-01-08T00:00:00+05:45")
        self.assertEqual([x["date"] for x in output["days"]],[WED,THU,FRI])
        self.assertEqual([x["count"] for x in output["days"]],[6,2,0])
        self.assertEqual(output["total"],8)
        self.assertFalse(output["truncated"])
        repeated=suggest(self,offer(WED,FRI))
        self.assertEqual(repeated,view)
        self.assertEqual(self.state(),saved)
        self.assertEqual(self.app.disk(),checkpoint)

    def test_actual_spring_and_fall_skips_ambiguous_gap_and_elapsed_length(self):
        zone="Europe/Berlin"
        saved=persist(self,rules(zone,{7:work(("00:30","05:00"))}))
        checkpoint=self.app.disk()
        for day,midnight,after in ((DATESS_CA[0],"+01:00","+02:00"),(DATESS_CA[1],"+02:00","+01:00")):
            with self.subTest(day=day):
                got=suggest(self,offer(day))["suggestions"]
                allowed=("00:30","01:00","03:00","03:30","04:00","04:30")
                self.assertEqual(tuple(x["startTime"] for x in got["slots"]),allowed)
                for i,row in enumerate(got["slots"]):
                    expect_slot(self,row,zone,day,allowed[i],midnight if i<2 else after,30)
                self.assertGreater(got["days"][0]["skippedDst"],0)
                longer=suggest(self,offer(day,duration=120))["suggestions"]
                self.assertEqual([x["startTime"] for x in longer["slots"]],["03:00"])
                expect_slot(self,longer["slots"][0],zone,day,"03:00",after,120)
        self.assertEqual(self.state(),saved)
        self.assertEqual(self.app.disk(),checkpoint)

    def test_half_hour_lord_howe_transition_and_skipped_entire_apia_day(self):
        zone="Australia/Lord_Howe"; day="2026-10-04"
        persist(self,rules(zone,{7:work(("01:00","03:30"))}))
        got=suggest(self,offer(day,duration=15,step=15))["suggestions"]
        allowed=("01:00","01:15","01:30","02:30","02:45","03:00","03:15")
        self.assertEqual(tuple(x["startTime"] for x in got["slots"]),allowed)
        for i,row in enumerate(got["slots"]):
            expect_slot(self,row,zone,day,allowed[i],"+10:30" if i<3 else "+11:00",15)
        pending=persist(self,rules("Pacific/Apia",{5:work(("09:00","10:00"))}))
        disk=self.app.disk()
        output=suggest(self,offer("2011-12-30"))["suggestions"]
        self.assertEqual(output["slots"],[])
        self.assertEqual(output["total"],0)
        self.assertEqual(self.state(),pending)
        self.assertEqual(self.app.disk(),disk)

    def test_invalid_dst_work_boundaries_fail_closed_and_scoped_csv_preserves_file(self):
        zone="Europe/Berlin"
        persist(self,rules(zone,{7:work(("02:30","04:00"))}))
        file=self.app.disk()
        for day in DATESS_CA:
            got=suggest(self,offer(day))["suggestions"]
            self.assertEqual((got["total"],got["slots"]),(0,[]))
        self.assertEqual(self.app.disk(),file)
        state=persist(self,kathmandu()); checkpoint=self.app.disk()
        reply=self.app.api("POST","/api/suggest",{"revision":state["revision"],**offer(WED,FRI,format="csv")})
        self.assertEqual(reply.status,200)
        self.assertIn('filename="slot-lab-suggestions.csv"',reply.headers["content-disposition"])
        content=reply.body.decode("utf-8-sig")
        iterator=csv.DictReader(io.StringIO(content,newline=""))
        records=list(iterator)
        self.assertEqual(iterator.fieldnames,["date","startTime","endTime","start","end","zone"])
        self.assertEqual(len(records),8)
        self.assertNotIn("2026-01-07T05:15Z",content)
        self.assertEqual(self.state(),state)
        self.assertEqual(self.app.disk(),checkpoint)

    def test_revision_and_inputs_abort_without_secret_csv_or_prior_mutation(self):
        initial=persist(self,kathmandu()); before=self.app.disk(); rev=initial["revision"]
        for query in (
            offer(FRI,WED),offer("2026-02-29"),offer("2026-01-01","2026-01-15"),offer(WED,duration=4),
            offer(WED,duration=481),offer(WED,step=121),offer(WED,step=True),offer(WED,format="xml"),
        ):
            with self.subTest(query=query):suggest(self,query,rev=rev,expect=400)
        for invalid in (
            {**kathmandu(),"zone":"Unknown/Timezone"},
            {**kathmandu(),"busy":[segment("2026-01-07T09:00:00","2026-01-07T10:00+05:45")]},
            rules("Asia/Kathmandu",{3:work(("09:00","10:00"),("09:30","11:00"))}),
            rules("Asia/Kathmandu",{3:work(("24:00","24:00"))}),
        ):
            with self.subTest(invalid=invalid):persist(self,invalid,rev=rev,expect=400)
        self.assertEqual(self.app.disk(),before)
        revised=persist(self,{**kathmandu(),"busy":[]},rev=rev); exact=self.app.disk()
        answer=self.app.api("POST","/api/suggest",{"revision":rev,**offer(WED,format="csv")})
        self.assertEqual(answer.status,409)
        self.assertTrue(answer.headers["content-type"].startswith("application/json"))
        self.assertNotIn("content-disposition",answer.headers)
        self.assertEqual(self.state(),revised)
        self.assertEqual(self.app.disk(),exact)

    def test_cli_copy_restart_exact_preview_and_private_destination(self):
        saved=persist(self,kathmandu()); original=self.app.disk()
        raw=self.app.api("GET","/api/backup")
        self.assertEqual(raw.status,200)
        backup=self.folder/"Отдельный исходник.json"; backup.write_bytes(raw.body)
        self.assertEqual(raw.json(),saved)
        self.assertEqual(raw.body,original[0])
        metadata=self.app.cli("inspect-backup",backup)
        self.assertEqual(metadata.returncode,0,metadata.stderr)
        summary=json.loads(metadata.stdout); self.assertEqual(summary["revision"],saved["revision"])
        self.assertNotIn("2026-01-07T05:15",metadata.stdout)
        other=self.folder/"Другая копия ярлыка.json"
        restored=self.app.cli("restore-backup",backup,"--db",other)
        self.assertEqual(restored.returncode,0,restored.stderr)
        self.assertEqual(other.read_bytes(),raw.body)
        invalid=self.app.cli("restore-backup",backup,"--db",other)
        self.assertNotEqual(invalid.returncode,0)
        fork=SlotProcess(other); self.addCleanup(fork.stop); fork.start()
        self.assertEqual(fork.api("GET","/api/state").json(),saved)
        first=fork.disk(); a=fork.api("POST","/api/suggest",{"revision":saved["revision"],**offer(WED,FRI)}).json()
        self.assertEqual(a["suggestions"]["total"],8)
        self.assertEqual(fork.stop(),0); fork.start()
        self.assertEqual(fork.disk(),first)
        self.assertEqual(self.app.disk(),original)
        self.assertEqual(backup.read_bytes(),raw.body)


    def test_exact_max_scope_and_preview_export_same_first_1000(self):
        full=rules("UTC",{i:work(("00:00","24:00")) for i in range(1,8)})
        saved=persist(self,full); current=self.app.disk()
        dates=("2026-01-01","2026-01-14")
        query=offer(*dates,duration=5,step=5)
        seen=suggest(self,query)["suggestions"]
        self.assertEqual((seen["total"],seen["truncated"],len(seen["slots"])),(4032,True,1000))
        self.assertEqual([x["count"] for x in seen["days"]],[288]*14)
        self.assertEqual((seen["slots"][0]["date"],seen["slots"][0]["startTime"]),(dates[0],"00:00"))
        self.assertEqual((seen["slots"][-1]["date"],seen["slots"][-1]["startTime"]),("2026-01-04","11:15"))
        response=self.app.api("POST","/api/suggest",{"revision":saved["revision"],**query,"format":"csv"})
        self.assertEqual(response.status,200)
        parsed=list(csv.DictReader(io.StringIO(response.body.decode("utf-8-sig"),newline="")))
        self.assertEqual(len(parsed),1000)
        self.assertEqual([{k:v for k,v in x.items() if k!="zone"} for x in parsed],seen["slots"])
        self.assertEqual(self.state(),saved)
        self.assertEqual(self.app.disk(),current)
