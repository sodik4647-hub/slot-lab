"""Independent real HTTP proof of the optional local-time helper for existing busy intervals."""
from slot_qa_support import SlotAcceptance
from test_slot_appointments_http import DATESS_CA,WED,kathmandu,offer,persist,rules,suggest,work

ROUTE="/api/busy/resolve"


def draft(a,b,start,end,**extra):
    return {"startDate":a,"endDate":b,"startTime":start,"endTime":end,**extra}


def resolve(test,body,*,rev=None,status=200):
    return test.cas("POST",ROUTE,body,rev=rev,expect=status)


def choice(local,utc,offset):
    return {"local":local,"utc":utc,"offset":offset}


def end(day,time,status,*options):
    return {"date":day,"time":time,"status":status,"choices":list(options)}


class SlotBusyHelperHTTPAcceptance(SlotAcceptance):
    def test_quarter_hour_unique_resolution_does_not_save_then_explicit_interval_does(self):
        original=persist(self,kathmandu()); rev=original["revision"]; bytes_before=self.app.disk()
        span=draft(WED,WED,"09:00","09:30")
        exact=resolve(self,span,rev=rev)
        expected_a=choice("2026-01-07T09:00+05:45","2026-01-07T03:15Z","+05:45")
        expected_b=choice("2026-01-07T09:30+05:45","2026-01-07T03:45Z","+05:45")
        self.assertEqual(exact,{"revision":rev,"resolution":{"zone":"Asia/Kathmandu",
            "start":end(WED,"09:00","unique",expected_a),"end":end(WED,"09:30","unique",expected_b)}})
        self.assertEqual(self.state(),original)
        self.assertEqual(self.app.disk(),bytes_before)
        before=suggest(self,offer(WED))["suggestions"]["slots"]
        self.assertEqual(before[0]["startTime"],"09:00")
        written=persist(self,{**kathmandu(),"busy":kathmandu()["busy"]+[{"start":expected_a["local"],"end":expected_b["local"]}]})
        self.assertEqual(written["revision"],rev+1)
        self.assertIn({"start":expected_a["utc"],"end":expected_b["utc"]},written["busy"])
        self.assertEqual(suggest(self,offer(WED))["suggestions"]["slots"],before[1:])

    def test_fall_same_wall_time_is_two_distinct_real_instants(self):
        day=DATESS_CA[1]; payload=rules("Europe/Berlin",{7:work(("00:30","05:00"))})
        original=persist(self,payload); checkpoint=self.app.disk(); rev=original["revision"]
        report=resolve(self,draft(day,day,"02:15","02:15"),rev=rev)["resolution"]
        earlier=choice(f"{day}T02:15+02:00",f"{day}T00:15Z","+02:00")
        later=choice(f"{day}T02:15+01:00",f"{day}T01:15Z","+01:00")
        self.assertEqual(report,{"zone":"Europe/Berlin","start":end(day,"02:15","ambiguous",earlier,later),
                                 "end":end(day,"02:15","ambiguous",earlier,later)})
        self.assertEqual(self.app.disk(),checkpoint)
        for a,b in ((earlier,earlier),(later,earlier)):
            rejected=persist(self,{**payload,"busy":[{"start":a["local"],"end":b["local"]}]},rev=rev,expect=400)
            self.assertEqual(rejected["error"],"invalid")
            self.assertEqual(self.app.disk(),checkpoint)
        accepted=persist(self,{**payload,"busy":[{"start":earlier["local"],"end":later["local"]}]},rev=rev)
        self.assertEqual(accepted["revision"],rev+1)
        self.assertEqual(accepted["busy"],[{"start":earlier["utc"],"end":later["utc"]}])

    def test_spring_gap_and_cross_midnight_end_resolve_independently(self):
        zone="Europe/Berlin"; day=DATESS_CA[0]; next_day="2026-03-30"
        known=persist(self,rules(zone,{7:work(("00:00","24:00"))})); checkpoint=self.app.disk()
        common=resolve(self,draft(day,day,"02:10","03:15"))["resolution"]
        self.assertEqual(common,{"zone":zone,"start":end(day,"02:10","nonexistent"),
            "end":end(day,"03:15","unique",choice(f"{day}T03:15+02:00",f"{day}T01:15Z","+02:00"))})
        turn=resolve(self,draft(day,next_day,"23:50","00:10"))["resolution"]
        self.assertEqual(turn["start"]["choices"],[choice(f"{day}T23:50+02:00",f"{day}T21:50Z","+02:00")])
        self.assertEqual(turn["end"]["choices"],[choice(f"{next_day}T00:10+02:00",f"{day}T22:10Z","+02:00")])
        # Helper does not enforce order as that requires the explicit saved choices.
        backward=resolve(self,draft(next_day,day,"00:10","23:50"))["resolution"]
        self.assertEqual(backward["start"],turn["end"])
        self.assertEqual(backward["end"],turn["start"])
        self.assertEqual(self.state(),known)
        self.assertEqual(self.app.disk(),checkpoint)

    def test_stale_zone_or_invented_client_timezone_never_replaces_real_plan(self):
        initial=persist(self,kathmandu()); old=initial["revision"]; before=self.app.disk()
        template=draft(WED,WED,"09:00","10:00")
        for bad in (
            draft(WED,WED,"24:00","10:00"),draft(WED,WED,"09:00:00","10:00"),
            draft("1999-12-31",WED,"09:00","10:00"),draft("2100-01-01",WED,"09:00","10:00"),
            draft(WED,WED,"09:00","10:00",zone="UTC"),draft(WED,WED,"09:00","10:00",format="csv"),
        ):
            with self.subTest(bad=bad):
                failure=self.app.api("POST",ROUTE,{"revision":old,**bad})
                self.assertEqual(failure.status,400,failure.body)
                self.assertNotIn("content-disposition",failure.headers)
        self.assertEqual(self.app.disk(),before)
        revised=persist(self,{**kathmandu(),"zone":"UTC"}); checkpoint=self.app.disk()
        stale=self.app.api("POST",ROUTE,{"revision":old,**template})
        self.assertEqual((stale.status,stale.json()["error"]),(409,"stale"))
        self.assertNotIn("content-disposition",stale.headers)
        answer=resolve(self,template,rev=revised["revision"])["resolution"]
        self.assertEqual(answer["zone"],"UTC")
        self.assertEqual(answer["start"]["choices"],[choice(f"{WED}T09:00+00:00",f"{WED}T09:00Z","+00:00")])
        self.assertEqual(self.state(),revised)
        self.assertEqual(self.app.disk(),checkpoint)
