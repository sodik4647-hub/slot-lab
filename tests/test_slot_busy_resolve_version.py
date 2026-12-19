"""Private live verification of offset-only helper, no calendar or storage effects."""
import unittest

from slot_qa_support import SlotAcceptance,SlotProcess


def config(zone):
    return {"zone":zone,"weekly":{str(key):{"openings":[],"breaks":[]} for key in range(1,8)},
            "exceptions":[],"busy":[]}


class SlotBusyResolveVersionAcceptance(SlotAcceptance):
    def resolve(self,start_date,start_time,end_date,end_time,revision):
        return self.cas("POST","/api/busy/resolve",{
            "startDate":start_date,"startTime":start_time,"endDate":end_date,"endTime":end_time},rev=revision)["resolution"]

    def require_zones(self,*names):
        ready=set(self.api("GET","/api/zones")["zones"])
        if not set(names)<=ready:
            self.skipTest("local timezone provider does not include required regional names")

    def test_actual_lord_howe_half_hour_folds_and_gap_are_exact_and_read_only(self):
        self.require_zones("Australia/Lord_Howe")
        saved=self.cas("PUT","/api/workspace",config("Australia/Lord_Howe"),rev=0)
        raw=self.app.disk()
        old=self.resolve("2027-04-04","01:45","2027-04-04","01:45",1)
        self.assertEqual(old["zone"],"Australia/Lord_Howe")
        self.assertEqual(old["start"],old["end"])
        self.assertEqual(old["start"],{"date":"2027-04-04","time":"01:45","status":"ambiguous","choices":[
            {"local":"2027-04-04T01:45+11:00","offset":"+11:00","utc":"2027-04-03T14:45Z"},
            {"local":"2027-04-04T01:45+10:30","offset":"+10:30","utc":"2027-04-03T15:15Z"},
        ]})
        spring=self.resolve("2026-10-04","02:15","2026-10-04","02:30",1)
        self.assertEqual(spring["start"],{"date":"2026-10-04","time":"02:15","status":"nonexistent","choices":[]})
        self.assertEqual(spring["end"],{"date":"2026-10-04","time":"02:30","status":"unique","choices":[
            {"local":"2026-10-04T02:30+11:00","utc":"2026-10-03T15:30Z","offset":"+11:00"}]})
        self.assertEqual(self.state(),saved)
        self.assertEqual(self.app.disk(),raw)

    def test_skipped_apia_date_independent_endpoints_and_initial_utc_no_file(self):
        result=self.resolve("2027-01-04","13:00","2027-01-04","13:00",0)
        self.assertEqual(result["start"],result["end"])
        self.assertEqual(result["start"]["choices"],[
            {"local":"2027-01-04T13:00+00:00","utc":"2027-01-04T13:00Z","offset":"+00:00"}])
        self.assertIsNone(self.app.disk())
        self.require_zones("Pacific/Apia")
        saved=self.cas("PUT","/api/workspace",config("Pacific/Apia"),rev=0)
        before=self.app.disk()
        skipped=self.resolve("2011-12-30","09:00","2011-12-31","09:00",1)
        self.assertEqual(skipped["start"]["status"],"nonexistent")
        self.assertEqual(skipped["start"]["choices"],[])
        self.assertEqual(skipped["end"]["choices"],[
            {"local":"2011-12-31T09:00+14:00","utc":"2011-12-30T19:00Z","offset":"+14:00"}])
        payload={"startDate":"2011-12-30","startTime":"09:00","endDate":"2011-12-31","endTime":"09:00"}
        for update in ({"zone":"UTC"},{"startDate":"1999-12-31"},{"startDate":"2027-02-29"},
                       {"startTime":"09:00:00"},{"endTime":"24:00"},{"startTime":"09:00+01:00"},
                       {"format":"csv"}):
            with self.subTest(update=update):
                rejected=self.app.api("POST","/api/busy/resolve",{"revision":1,**payload,**update})
                self.assertEqual((rejected.status,rejected.json()["error"]),(400,"invalid"))
                self.assertNotIn("content-disposition",rejected.headers)
        self.assertEqual(self.app.disk(),before)
        self.assertEqual(self.state(),saved)

    def test_two_client_zone_revision_and_explicit_choice_are_the_only_writes(self):
        self.require_zones("Europe/Berlin")
        created=self.cas("PUT","/api/workspace",config("Europe/Berlin"),rev=0)
        wall="2026-10-25"
        raw=self.app.disk()
        chosen=self.resolve(wall,"02:15",wall,"02:15",1)
        self.assertEqual([x["offset"] for x in chosen["start"]["choices"]],["+02:00","+01:00"])
        self.assertEqual(self.app.disk(),raw)
        peer=SlotProcess(self.folder/"Controlled separate client"); peer.port=self.app.port
        updated=peer.api("PUT","/api/workspace",{"revision":1,**config("UTC")})
        self.assertEqual(updated.status,200)
        after_peer=self.app.disk()
        query={"revision":1,"startDate":wall,"startTime":"02:15","endDate":wall,"endTime":"02:15"}
        stale=self.app.api("POST","/api/busy/resolve",query)
        self.assertEqual((stale.status,stale.json()["error"]),(409,"stale"))
        self.assertNotIn("resolution",stale.json())
        self.assertNotIn("content-disposition",stale.headers)
        fresh=self.resolve(wall,"02:15",wall,"02:15",2)
        self.assertEqual((fresh["zone"],fresh["start"]["status"],fresh["start"]["choices"][0]["offset"]),("UTC","unique","+00:00"))
        self.assertEqual(self.app.disk(),after_peer)
        original=self.cas("PUT","/api/workspace",config("Europe/Berlin"),rev=2)
        after_return=self.app.disk()
        choices=self.resolve(wall,"02:15",wall,"02:15",3)["start"]["choices"]
        earliest,latest=[item["local"] for item in choices]
        reversed_busy={"start":latest,"end":earliest}
        invalid=self.cas("PUT","/api/workspace",{**config("Europe/Berlin"),"busy":[reversed_busy]},rev=3,expect=400)
        self.assertEqual(invalid["error"],"invalid")
        self.assertEqual(self.app.disk(),after_return)
        self.assertEqual(self.state(),original)
        completed=self.cas("PUT","/api/workspace",{**config("Europe/Berlin"),"busy":[{"start":earliest,"end":latest}]},rev=3)
        self.assertEqual((completed["revision"],completed["busy"]),(4,[{"start":"2026-10-25T00:15Z","end":"2026-10-25T01:15Z"}]))
        self.assertEqual(created["busy"],[])
        disk=self.app.disk()
        self.assertEqual(self.app.stop(),0)
        self.app.start()
        self.assertEqual(self.state(),completed)
        self.assertEqual(self.app.disk(),disk)


if __name__=="__main__":
    unittest.main()
