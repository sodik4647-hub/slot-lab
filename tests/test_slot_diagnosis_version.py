"""Private live requested-start reasons, alternate-state and restart checks."""
import unittest

from slot_qa_support import SlotAcceptance,SlotProcess


def setup_day():
    days={str(n):{"openings":[],"breaks":[]} for n in range(1,8)}
    days["1"]={"openings":[{"start":"09:00","end":"14:00"}],
               "breaks":[{"start":"11:00","end":"12:00"}]}
    days["7"]={"openings":[{"start":"01:00","end":"05:00"},{"start":"23:00","end":"24:00"}],"breaks":[]}
    return days


class DiagnosisVersionAcceptance(SlotAcceptance):
    def config(self,zone="UTC"):
        return {"zone":zone,"weekly":setup_day(),"exceptions":[],"busy":[]}

    def diagnose(self,date,when,duration=30,step=30,*,revision=None):
        return self.cas("POST","/api/diagnose",{"date":date,"startTime":when,"durationMinutes":duration,
                                               "stepMinutes":step},rev=revision)["diagnosis"]

    def test_timing_precedence_nearest_exact_and_report_is_read_only(self):
        day="2027-01-04"; config=self.config()
        config["busy"]=[{"start":f"{day}T09:00Z","end":f"{day}T10:00Z"},
                        {"start":f"{day}T11:00Z","end":f"{day}T11:17Z"}]
        config["exceptions"]=[{"date":"2027-01-05","openings":[],"breaks":[]}]
        saved=self.cas("PUT","/api/workspace",config,rev=0)
        raw=self.app.disk()
        grid=self.diagnose(day,"09:10",revision=1)
        self.assertEqual((grid["status"],grid["slot"]),("off_grid",None))
        self.assertEqual([x["startTime"] for x in grid["nearest"]],["10:00","10:30","12:00"])
        authority=self.cas("POST","/api/suggest",
                           {"fromDate":day,"durationMinutes":30,"stepMinutes":30},rev=1)["suggestions"]["slots"]
        self.assertEqual(grid["nearest"],authority[:3])
        self.assertEqual(self.diagnose(day,"09:00",revision=1)["status"],"busy")
        pause=self.diagnose(day,"11:00",revision=1)
        self.assertEqual((pause["status"],pause["slot"]),("break",None))
        self.assertNotIn("11:17",str(pause))
        aligned=self.diagnose(day,"10:30",revision=1)
        self.assertEqual((aligned["status"],aligned["slot"],aligned["nearest"]),("available",authority[1],[]))
        self.assertEqual(self.diagnose(day,"13:30",60,revision=1)["status"],"ends_after_opening")
        self.assertEqual(self.diagnose(day,"14:00",30,revision=1)["status"],"outside_opening")
        closed=self.diagnose("2027-01-05","10:30",revision=1)
        self.assertEqual((closed["rule"],closed["status"],closed["nearest"]),("exception","closed",[]))
        self.assertEqual(self.state(),saved)
        self.assertEqual(self.app.disk(),raw)

    def test_dst_reasons_distinct_and_end_of_day_is_only_wall_metadata_on_refusal(self):
        if "Europe/Berlin" not in self.api("GET","/api/zones")["zones"]:
            self.skipTest("local timezone provider does not include Berlin")
        config=self.config("Europe/Berlin")
        self.cas("PUT","/api/workspace",config,rev=0)
        raw=self.app.disk()
        for case in (
            ("2026-03-29","02:15",30,"nonexistent_start"),("2026-03-29","01:45",30,"nonexistent_end"),
            ("2026-03-29","01:30",120,"elapsed_mismatch"),("2026-10-25","02:15",30,"ambiguous_start"),
            ("2026-10-25","01:45",30,"ambiguous_end"),
        ):
            day,when,duration,want=case
            with self.subTest(case=case):
                detail=self.diagnose(day,when,duration,15,revision=1)
                self.assertEqual((detail["status"],detail["slot"]),(want,None))
                offered=self.cas("POST","/api/suggest",{"fromDate":day,"durationMinutes":duration,"stepMinutes":15},
                                 rev=1)["suggestions"]["slots"]
                self.assertLessEqual(len(detail["nearest"]),3)
                for nearest in detail["nearest"]:
                    self.assertIn(nearest,offered)
        late=self.diagnose("2026-10-25","23:50",30,5,revision=1)
        self.assertEqual((late["status"],late["endTime"],late["slot"]),("ends_after_opening",None,None))
        midnight=self.diagnose("2026-10-25","23:30",30,15,revision=1)
        self.assertEqual((midnight["status"],midnight["endTime"]),("available","24:00"))
        self.assertEqual(midnight["slot"]["end"],"2026-10-26T00:00+01:00")
        self.assertEqual(self.app.disk(),raw)
        config["exceptions"]=[{"date":"2026-10-25","openings":[{"start":"01:00","end":"05:00"}],
                               "breaks":[{"start":"02:00","end":"02:15"}]}]
        self.cas("PUT","/api/workspace",config,rev=1)
        unresolved=self.diagnose("2026-10-25","03:30",revision=2)
        self.assertEqual((unresolved["status"],unresolved["slot"],unresolved["nearest"]),("dst_unavailable",None,[]))

    def test_stale_after_other_client_and_restore_exact(self):
        config=self.config()
        self.cas("PUT","/api/workspace",config,rev=0)
        day="2027-01-04"; old=self.diagnose(day,"10:30",revision=1)
        self.assertEqual(old["status"],"available")
        peer=SlotProcess(self.folder/"Controlled peer"); peer.port=self.app.port
        config["busy"]=[{"start":f"{day}T10:30Z","end":f"{day}T11:00Z"}]
        payload={"revision":1,**config}
        self.assertEqual(peer.api("PUT","/api/workspace",payload).status,200)
        saved=self.state(); raw=self.app.disk()
        query={"revision":1,"date":day,"startTime":"10:30","durationMinutes":30,"stepMinutes":30}
        lost=self.app.api("POST","/api/diagnose",query)
        self.assertEqual((lost.status,lost.json()["error"]),(409,"stale"))
        self.assertNotIn("content-disposition",lost.headers)
        self.assertNotIn("diagnosis",lost.json())
        forbidden=self.app.api("POST","/api/diagnose",{"format":"csv",**query,"revision":2})
        self.assertEqual(forbidden.status,400)
        self.assertNotIn("content-disposition",forbidden.headers)
        current=self.diagnose(day,"10:30",revision=2)
        self.assertEqual((current["status"],current["slot"]),("busy",None))
        self.assertEqual(self.app.disk(),raw)
        self.assertEqual(self.app.stop(),0)
        self.app.start()
        self.assertEqual(self.state(),saved)
        self.assertEqual(self.diagnose(day,"10:30",revision=2),current)
        self.assertEqual(self.app.disk(),raw)


if __name__=="__main__":
    unittest.main()
