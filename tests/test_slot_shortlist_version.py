"""Private live two-client shortlist response/version and file guarantees."""
from datetime import datetime,timezone
import unittest

from slot_qa_support import SlotAcceptance,SlotProcess


def pair(entry):
    return {key:entry[key] for key in ("start","end")}


def utc_alias(entry):
    return {k:datetime.fromisoformat(v).astimezone(timezone.utc).isoformat(timespec="minutes").replace("+00:00","Z")
            for k,v in pair(entry).items()}


class SlotShortlistRevisionAcceptance(SlotAcceptance):
    def config(self,zone="UTC"):
        rules={str(key):{"openings":[],"breaks":[]} for key in range(1,8)}
        rules["1"]["openings"]=[{"start":"09:00","end":"12:30"}]
        rules["7"]["openings"]=[{"start":"01:00","end":"05:00"}]
        return {"zone":zone,"weekly":rules,"exceptions":[],"busy":[]}

    def test_second_client_blocks_previously_offered_pair_and_stale_txt_is_never_attached(self):
        config=self.config()
        original=self.cas("PUT","/api/workspace",config,rev=0)
        scope={"fromDate":"2027-01-04","durationMinutes":30,"stepMinutes":30}
        candidates=self.cas("POST","/api/suggest",scope,rev=1)["suggestions"]["slots"]
        selection=[pair(candidates[1]),pair(candidates[0])]
        before=self.app.disk()
        result=self.cas("POST","/api/shortlist",scope|{"selected":selection},rev=1)["shortlist"]
        self.assertEqual(result["slots"],candidates[:2])
        self.assertEqual(self.app.disk(),before)
        second_client=SlotProcess(self.folder/"Only planning peer"); second_client.port=self.app.port
        saved=second_client.api("PUT","/api/workspace",{
            "revision":original["revision"],**config,"busy":[{"start":"2027-01-04T09:00Z","end":"2027-01-04T09:30Z"}]})
        self.assertEqual(saved.status,200)
        self.assertEqual(saved.json()["revision"],2)
        revised=self.app.disk()
        stale=self.app.api("POST","/api/shortlist",{"revision":1,**scope,"selected":selection,"format":"text"})
        self.assertEqual((stale.status,stale.json()["error"]),(409,"stale"))
        self.assertNotIn("content-disposition",stale.headers)
        mismatch=self.app.api("POST","/api/shortlist",{"revision":2,**scope,"selected":selection,"format":"text"})
        self.assertEqual((mismatch.status,mismatch.json()["error"]),(400,"invalid"))
        self.assertNotIn("content-disposition",mismatch.headers)
        current=self.cas("POST","/api/suggest",scope,rev=2)["suggestions"]["slots"]
        self.assertEqual(current[0]["startTime"],"09:30")
        accepted=self.cas("POST","/api/shortlist",scope|{"selected":[pair(current[0]),pair(current[1])]},rev=2)["shortlist"]
        self.assertEqual(accepted["slots"],current[:2])
        self.assertEqual(self.app.disk(),revised)
        self.assertEqual(self.state(),saved.json())

    def test_mathematically_available_but_hidden_pair_and_absolute_duplicate_refused(self):
        config=self.config()
        for day in config["weekly"].values():
            day["openings"]=[{"start":"00:00","end":"24:00"}]
        self.cas("PUT","/api/workspace",config,rev=0)
        scope={"fromDate":"2027-01-04","toDate":"2027-01-17","durationMinutes":5,"stepMinutes":5}
        broad=self.cas("POST","/api/suggest",scope,rev=1)["suggestions"]
        self.assertEqual((broad["total"],len(broad["slots"]),broad["truncated"]),(4032,1000,True))
        actual=self.cas("POST","/api/suggest",
                        {"fromDate":"2027-01-10","durationMinutes":5,"stepMinutes":5},rev=1)["suggestions"]
        hidden=pair(actual["slots"][0]); first=broad["slots"][0]
        self.assertNotIn(hidden,[pair(row) for row in broad["slots"]])
        before=self.app.disk()
        for selection in ([pair(first),hidden],[pair(first),utc_alias(first)]):
            reply=self.app.api("POST","/api/shortlist",{"revision":1,**scope,"selected":selection,"format":"text"})
            self.assertEqual(reply.status,400)
            self.assertNotIn("content-disposition",reply.headers)
        five=[utc_alias(row) for row in reversed(broad["slots"][:5])]
        plain=self.app.api("POST","/api/shortlist",{"revision":1,**scope,"selected":five,"format":"text"})
        self.assertEqual(plain.status,200)
        self.assertEqual(plain.headers["content-disposition"],'attachment; filename="slot-lab-shortlist.txt"')
        result=self.cas("POST","/api/shortlist",scope|{"selected":five},rev=1)["shortlist"]
        self.assertEqual(result["count"],5)
        self.assertEqual(result["slots"],broad["slots"][:5])
        self.assertEqual(plain.body,result["text"].encode())
        self.assertEqual(len(result["text"].splitlines()),7)
        self.assertEqual(self.app.disk(),before)
        self.assertEqual(self.state()["revision"],1)


if __name__=="__main__":
    unittest.main()
