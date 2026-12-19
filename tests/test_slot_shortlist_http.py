"""Actual read-only selected-slot workflow; never reserves or contacts."""
from datetime import datetime,timedelta,timezone
import json

from slot_qa_support import SlotAcceptance,SlotProcess
from test_slot_appointments_http import FRI,THU,WED,aware,kathmandu,offer,persist,rules,suggest,work

ROUTE="/api/shortlist"


def pair(row):
    return {key:row[key] for key in ("start","end")}


def share(test,query,selected,*,revision=None,status=200,**changes):
    return test.cas("POST",ROUTE,{**query,"selected":selected,**changes},rev=revision,expect=status)


def utc(value):
    return aware(value).astimezone(timezone.utc).isoformat(timespec="minutes").replace("+00:00","Z")


def text(expected,zone,duration):
    prefix=f"Предлагаемое время: {zone}. Длительность: {duration} мин."
    choices=[f"{v['start']} → {v['end']}" for v in expected]
    return [prefix,*choices,"Выбор времени не является бронированием."]


class SlotShortlistHTTPAcceptance(SlotAcceptance):
    def test_explicit_mixed_order_selection_is_canonical_and_keeps_offsets_across_midnight(self):
        state=persist(self,kathmandu()); rev=state["revision"]; checkpoint=self.app.disk()
        scope=offer(WED,FRI); rows=suggest(self,scope)["suggestions"]["slots"]
        picked=[rows[7],rows[5],rows[1],rows[0],rows[3]]
        canonical=sorted(picked,key=lambda row:aware(row["start"]))
        submitted=[{k:utc(v) for k,v in pair(picked[0]).items()},*(pair(row) for row in picked[1:])]
        response=share(self,scope,submitted,revision=rev)
        shortlist=response["shortlist"]
        self.assertEqual(response["revision"],rev)
        self.assertEqual((shortlist["zone"],shortlist["fromDate"],shortlist["toDate"],shortlist["durationMinutes"],shortlist["stepMinutes"],shortlist["count"]),
                         ("Asia/Kathmandu",WED,FRI,30,30,5))
        self.assertEqual(set(shortlist),{"zone","fromDate","toDate","durationMinutes","stepMinutes","count","slots","text"})
        self.assertEqual(shortlist["slots"],canonical)
        self.assertEqual([line for line in shortlist["text"].splitlines() if line],text(canonical,"Asia/Kathmandu",30))
        self.assertIn("2026-01-08T00:00+05:45",shortlist["text"])
        self.assertNotIn(rows[2]["start"],shortlist["text"])
        self.assertNotIn("2026-01-07T05:15Z",shortlist["text"])
        for secret_field in ("busy","weekly","exceptions","contact","phone","id","note","reference"):
            self.assertNotIn(secret_field,shortlist)
        requested={"revision":rev,**scope,"selected":submitted,"format":"text"}
        received=self.app.api("POST",ROUTE,requested)
        self.assertEqual(received.status,200)
        self.assertTrue(received.headers["content-type"].startswith("text/plain"))
        self.assertIn('filename="slot-lab-shortlist.txt"',received.headers["content-disposition"])
        self.assertEqual(received.body,shortlist["text"].encode("utf-8"))
        self.assertNotIn(b"\r",received.body)
        self.assertEqual(self.state(),state)
        self.assertEqual(self.app.disk(),checkpoint)

    def test_only_unique_visible_current_scope_not_just_any_free_time(self):
        initial=persist(self,kathmandu()); raw=self.app.disk()
        scope=offer(WED,FRI); slots=suggest(self,scope)["suggestions"]["slots"]
        one,two,late=(pair(slots[i]) for i in (0,1,7))
        equivalent={key:utc(v) for key,v in one.items()}
        for selected in ([one],[one,two,one],[one,equivalent],[pair(r) for r in slots[:6]],
                         [one,{"start":two["start"],"end":late["end"]}],[one,{**two,"name":"Fictional placeholder"}]):
            with self.subTest(selected=selected):
                share(self,scope,selected,status=400)
        for query,picks in (
            (offer(WED),[one,late]),
            (offer(WED,FRI,duration=15),[one,two]),
            (offer(WED,FRI,step=45),[one,two]),
        ):
            with self.subTest(query=query):share(self,query,picks,status=400)
        share(self,scope,[one,two],format="csv",status=400)
        self.assertEqual(self.state(),initial)
        self.assertEqual(self.app.disk(),raw)

    def test_truncation_cannot_be_used_to_share_unseen_match(self):
        state=persist(self,rules("UTC",{week:work(("00:00","24:00")) for week in range(1,8)}))
        raw=self.app.disk(); scope=offer("2026-01-01","2026-01-14",duration=5,step=5)
        inside=suggest(self,scope)["suggestions"]
        self.assertEqual(inside["total"],4032)
        visible=inside["slots"]
        self.assertEqual(len(visible),1000)
        safe=share(self,scope,[pair(visible[999]),pair(visible[0])])["shortlist"]
        self.assertEqual(safe["slots"],[visible[0],visible[999]])
        first=aware(visible[999]["end"]); last=first+timedelta(minutes=5)
        hidden={"start":first.isoformat(timespec="minutes"),"end":last.isoformat(timespec="minutes")}
        share(self,scope,[pair(visible[0]),hidden],status=400)
        self.assertEqual(self.state(),state)
        self.assertEqual(self.app.disk(),raw)

    def test_stale_after_second_operator_never_exports_or_changes_workspace(self):
        initial=persist(self,kathmandu()); old_rev=initial["revision"]
        scope=offer(WED,FRI); options=suggest(self,scope)["suggestions"]["slots"]
        submitted=[pair(options[0]),pair(options[2])]
        first=share(self,scope,submitted)["shortlist"]
        self.assertEqual(first["count"],2)
        changed=kathmandu()
        changed["busy"].append({"start":options[0]["start"],"end":options[0]["end"]})
        latest=persist(self,changed,rev=old_rev); raw=self.app.disk()
        obsolete=self.app.api("POST",ROUTE,{"revision":old_rev,**scope,"selected":submitted,"format":"text"})
        self.assertEqual(obsolete.status,409)
        self.assertTrue(obsolete.headers["content-type"].startswith("application/json"))
        self.assertNotIn("content-disposition",obsolete.headers)
        self.assertEqual(obsolete.json()["error"],"stale")
        share(self,scope,submitted,status=400)
        remaining=suggest(self,scope)["suggestions"]["slots"]
        self.assertNotIn(options[0],remaining)
        candidates=remaining[:2]
        valid=share(self,scope,[pair(r) for r in candidates])["shortlist"]
        self.assertEqual(valid["slots"],candidates)
        self.assertEqual(self.state(),latest)
        self.assertEqual(self.app.disk(),raw)

    def test_backups_are_still_schema1_without_shortlist_fields_even_after_export(self):
        state=persist(self,kathmandu()); expected=self.app.disk()
        q=offer(WED); chosen=[pair(x) for x in suggest(self,q)["suggestions"]["slots"][:2]]
        share(self,q,chosen)
        response=self.app.api("POST",ROUTE,{"revision":state["revision"],**q,"selected":chosen,"format":"text"})
        self.assertEqual(response.status,200)
        backup=self.app.api("GET","/api/backup")
        self.assertEqual(backup.body,expected[0])
        self.assertEqual(set(backup.json()),{"schema","revision","zone","weekly","exceptions","busy"})
        self.assertNotIn("shortlist",json.dumps(backup.json()))
        source=self.folder/"Отдельный исходный журнал.json";source.write_bytes(backup.body)
        sample=self.folder/"Демо отдельно.json"
        restored=self.app.cli("restore-backup",source,"--db",sample)
        self.assertEqual(restored.returncode,0,restored.stderr)
        self.assertEqual(sample.read_bytes(),backup.body)
        fork=SlotProcess(sample);self.addCleanup(fork.stop);fork.start()
        self.assertEqual(fork.api("GET","/api/state").json(),state)
        frozen=fork.disk()
        copy=fork.api("POST",ROUTE,{"revision":state["revision"],**q,"selected":chosen,"format":"text"})
        self.assertEqual(copy.body,response.body)
        self.assertEqual(fork.disk(),frozen)
        self.assertEqual(self.app.disk(),expected)
