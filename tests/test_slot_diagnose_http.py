"""Independent requested-time explanation through the real loopback server."""
from zoneinfo import ZoneInfo
from slot_qa_support import SlotAcceptance
from test_slot_appointments_http import DATESS_CA,FRI,THU,WED,aware,kathmandu,offer,persist,rules,suggest,work

ROUTE="/api/diagnose"


def sense(day=WED,start="09:00",duration=30,step=30,**extra):
    return {"date":day,"startTime":start,"durationMinutes":duration,**({"stepMinutes":step} if step is not None else {}),**extra}


def diagnose(test,body=None,*,rev=None,status=200):
    return test.cas("POST",ROUTE,sense() if body is None else body,rev=rev,expect=status)


def clock(s):
    h,m=map(int,s.split(":"));return 60*h+m


def independent_near(rows,start):
    now=clock(start)
    return sorted(rows,key=lambda row:(abs(clock(row["startTime"])-now),clock(row["startTime"])))[:3]


class SlotDiagnosisHTTPAcceptance(SlotAcceptance):
    def test_exact_available_uses_authoritative_aware_slot_and_24_boundary(self):
        state=persist(self,kathmandu()); rev=state["revision"]; checkpoint=self.app.disk()
        offered=suggest(self,offer(WED),rev=rev)["suggestions"]["slots"]
        for row in (offered[0],offered[-1]):
            with self.subTest(start=row["startTime"]):
                whole=diagnose(self,sense(start=row["startTime"]),rev=rev)
                self.assertEqual(whole["revision"],rev)
                exact=whole["diagnosis"]
                self.assertEqual(set(exact),{"zone","date","startTime","endTime","durationMinutes","stepMinutes","rule","status","slot","nearest"})
                self.assertEqual((exact["zone"],exact["date"],exact["status"],exact["rule"]),("Asia/Kathmandu",WED,"available","weekly"))
                self.assertEqual(exact["slot"],row)
                self.assertEqual(exact["nearest"],[])
        target=diagnose(self,sense(start="23:30"))["diagnosis"]
        self.assertEqual(target["endTime"],"24:00")
        self.assertEqual(aware(target["slot"]["end"]).astimezone(ZoneInfo("Asia/Kathmandu")).isoformat(),"2026-01-08T00:00:00+05:45")
        self.assertEqual(self.state(),state)
        self.assertEqual(self.app.disk(),checkpoint)

    def test_halfopen_reason_boundary_nearest_ties_closed_and_exception_override(self):
        state=persist(self,kathmandu()); raw=self.app.disk()
        rows=suggest(self,offer(WED))["suggestions"]["slots"]
        for start,reason,close in (
            ("08:45","outside_opening",["09:00","09:30","12:00"]),
            ("09:15","off_grid",["09:00","09:30","12:00"]),
            ("10:00","busy",["09:30","09:00","12:00"]),
            ("11:30","break",["12:00","12:30","09:30"]),
            ("12:45","ends_after_opening",["12:30","12:00","09:30"]),
            ("23:45","ends_after_opening",["23:30","23:00","12:30"]),
        ):
            with self.subTest(start=start,reason=reason):
                result=diagnose(self,sense(start=start))["diagnosis"]
                self.assertEqual((result["status"],result["slot"]),(reason,None))
                self.assertEqual([x["startTime"] for x in result["nearest"]],close)
                self.assertEqual(result["nearest"],independent_near(rows,start))
                self.assertTrue(all(x["date"]==WED for x in result["nearest"]))
        closed=diagnose(self,sense(FRI,"13:30"))["diagnosis"]
        self.assertEqual((closed["rule"],closed["status"],closed["nearest"],closed["slot"]),("exception","closed",[],None))
        changed=diagnose(self,sense(THU,"08:00"))["diagnosis"]
        self.assertEqual((changed["rule"],changed["status"]),("exception","outside_opening"))
        self.assertEqual([x["startTime"] for x in changed["nearest"]],["15:00","15:30"])
        self.assertEqual(self.state(),state)
        self.assertEqual(self.app.disk(),raw)

    def test_real_clock_transitions_explain_start_end_elapsed_and_day_boundary(self):
        zone="Europe/Berlin"
        saved=persist(self,rules(zone,{7:work(("00:30","05:00"))})); raw=self.app.disk()
        for day,reason_start,reason_end,offset in (
            (DATESS_CA[0],"nonexistent_start","nonexistent_end","+02:00"),
            (DATESS_CA[1],"ambiguous_start","ambiguous_end","+01:00"),
        ):
            for start,duration,step,reason in (
                ("02:15",15,15,reason_start),
                ("01:45",15,15,reason_end),
                ("01:00",120,30,"elapsed_mismatch"),
            ):
                with self.subTest(day=day,start=start,duration=duration):
                    row=diagnose(self,sense(day,start,duration,step))["diagnosis"]
                    visible=suggest(self,offer(day,duration=duration,step=step))["suggestions"]["slots"]
                    self.assertEqual((row["status"],row["slot"]),(reason,None))
                    self.assertEqual(row["nearest"],independent_near(visible,start))
            accepted=diagnose(self,sense(day,"03:00"))["diagnosis"]
            self.assertEqual(accepted["status"],"available")
            self.assertTrue(accepted["slot"]["start"].endswith(offset))
        self.assertEqual(self.state(),saved)
        self.assertEqual(self.app.disk(),raw)
        later=persist(self,rules(zone,{7:work(("02:30","05:00"))}))
        before=self.app.disk()
        blocked=diagnose(self,sense(DATESS_CA[1],"03:30"),rev=later["revision"])["diagnosis"]
        self.assertEqual((blocked["status"],blocked["nearest"],blocked["slot"]),("dst_unavailable",[],None))
        self.assertEqual(self.state(),later)
        self.assertEqual(self.app.disk(),before)

    def test_unknown_format_offgrid_or_faulty_dates_and_stale_query_never_write_or_export(self):
        before=persist(self,kathmandu()); old=before["revision"]; raw=self.app.disk()
        for content in (
            sense(start="24:00"),sense(start="9:00"),sense(start="09:00:00"),sense(start=900),
            sense(day="2026-02-29"),sense(day="1999-12-31"),sense(duration=0),sense(step=121),
            sense(format="csv"),
        ):
            with self.subTest(content=content):
                ca=self.app.api("POST",ROUTE,{"revision":old,**content})
                self.assertEqual(ca.status,400,ca.body)
                self.assertNotIn("content-disposition",ca.headers)
        self.assertEqual(self.app.disk(),raw)
        first=diagnose(self,sense(start="10:00"),rev=old)["diagnosis"]
        self.assertEqual(first["status"],"busy")
        for key in ("busy","weekly","exceptions","contact","phone","name","note","reference"):
            self.assertNotIn(key,first)
        new=kathmandu(); new["busy"]=[]
        current=persist(self,new,rev=old); after=self.app.disk()
        denied=self.app.api("POST",ROUTE,{"revision":old,**sense(start="10:00")})
        self.assertEqual((denied.status,denied.json()["error"]),(409,"stale"))
        self.assertNotIn("content-disposition",denied.headers)
        answer=diagnose(self,sense(start="10:00",step=None),rev=current["revision"])["diagnosis"]
        self.assertEqual((answer["status"],answer["stepMinutes"]),("available",15))
        self.assertEqual(self.state(),current)
        self.assertEqual(self.app.disk(),after)

    def test_precedence_keeps_outside_before_offgrid_and_grid_before_busy_or_break(self):
        state=persist(self,kathmandu()); raw=self.app.disk()
        for start,expected in (("08:50","outside_opening"),("10:05","off_grid"),("11:35","off_grid"),("11:30","break"),("10:30","busy")):
            with self.subTest(start=start):
                self.assertEqual(diagnose(self,sense(start=start))["diagnosis"]["status"],expected)
        self.assertEqual(self.state(),state)
        self.assertEqual(self.app.disk(),raw)
