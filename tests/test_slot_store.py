"""Synthetic persistent workspace, revision race and atomic recovery."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import tempfile
from threading import Barrier
import unittest
from unittest.mock import patch

from slot_data import SlotError,list_zones
from slot_disk import LocalFile,StorageError
from slot_store import CONFIG_FIELDS,SlotStore,StaleRevision,blank_state,decode_backup,encode_backup


def workspace(zone="UTC"):
    clean=blank_state()
    values={key:clean[key] for key in CONFIG_FIELDS}
    values["zone"]=zone
    values["weekly"]["1"]["openings"]=[{"start":"09:00","end":"11:00"}]
    return values


class SlotStorageAcceptance(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(prefix="slot-workspace-")
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/"Учебные правила студии.json"

    def checkpoint(self):
        return self.path.read_bytes(),self.path.stat().st_mtime_ns

    def test_failed_replace_and_exact_utc_equivalence_leave_saved_revision_and_bytes(self):
        first=workspace()
        first["busy"]=[{"start":"2027-01-04T10:00+01:00","end":"2027-01-04T10:30+01:00"}]
        with SlotStore(self.path) as store:
            self.assertFalse(self.path.exists())
            initial=store.put(0,**first)
            self.assertEqual(initial["busy"],[{"start":"2027-01-04T09:00Z","end":"2027-01-04T09:30Z"}])
            before=self.checkpoint()
            same={**first,"busy":[{"start":"2027-01-04T09:00Z","end":"2027-01-04T09:30Z"}]}
            self.assertEqual(store.put(1,**same),initial)
            self.assertEqual(self.checkpoint(),before)
            change={**first,"exceptions":[{"date":"2027-01-04","openings":[],"breaks":[]}]}
            with patch("slot_disk.os.replace",side_effect=OSError("test I/O failure")):
                with self.assertRaises(StorageError):
                    store.put(1,**change)
            self.assertEqual(store.get(),initial)
            self.assertEqual(self.checkpoint(),before)
            self.assertFalse(list(self.path.parent.glob(".slot-lab-*")))
            result=store.preview(1,fromDate="2027-01-04",durationMinutes=30,stepMinutes=30)
            self.assertEqual([x["startTime"] for x in result["suggestions"]["slots"]],["09:30","10:00","10:30"])
            self.assertEqual(self.checkpoint(),before)
            updated=store.put(1,**change)
            self.assertEqual(updated["revision"],2)
            result=store.preview(2,fromDate="2027-01-04",durationMinutes=30)
            self.assertEqual(result["suggestions"]["days"][0]["status"],"closed")
            current=self.checkpoint()
        with SlotStore(self.path) as reopened:
            self.assertEqual(reopened.get(),updated)
            self.assertEqual(reopened.backup(),current[0])
            self.assertEqual(self.checkpoint(),current)

    def test_two_operator_saves_only_one_commits_and_preview_from_old_revision_is_refused(self):
        with SlotStore(self.path) as book:
            book.put(0,**workspace())
            alternatives=[]
            for ending in ("11:30","12:00"):
                item=workspace()
                item["weekly"]["1"]["openings"][0]["end"]=ending
                alternatives.append(item)
            gate=Barrier(2,timeout=4)
            def persist(payload):
                gate.wait()
                try:
                    return book.put(1,**payload)
                except StaleRevision:
                    return None
            with ThreadPoolExecutor(max_workers=2) as pool:
                results=list(pool.map(persist,alternatives))
            committed=[result for result in results if result]
            self.assertEqual(len(committed),1)
            self.assertEqual(committed[0],book.get())
            self.assertEqual(committed[0]["revision"],2)
            original=self.checkpoint()
            with self.assertRaises(StaleRevision):
                book.preview(1,fromDate="2027-01-04",durationMinutes=30)
            self.assertEqual(decode_backup(original[0]),committed[0])
            self.assertEqual(self.checkpoint(),original)

    def test_tz_edit_keeps_absolute_busy_while_reinterpreting_schedule(self):
        names=list_zones()
        if not {"Europe/Berlin","Europe/Moscow"}<=set(names):
            self.skipTest("local timezone provider does not include required European names")
        prior=workspace("Europe/Berlin")
        prior["busy"]=[{"start":"2027-01-04T09:15+01:00","end":"2027-01-04T09:45+01:00"}]
        with SlotStore(self.path) as store:
            first=store.put(0,**prior)
            berlin=store.preview(1,fromDate="2027-01-04",durationMinutes=30,stepMinutes=15)["suggestions"]
            self.assertEqual([x["startTime"] for x in berlin["slots"]],["09:45","10:00","10:15","10:30"])
            self.assertTrue(all(x["start"].endswith("+01:00") for x in berlin["slots"]))
            next_config={**prior,"zone":"Europe/Moscow","busy":first["busy"]}
            second=store.put(1,**next_config)
            self.assertEqual(second["busy"],first["busy"])
            self.assertEqual(second["weekly"],first["weekly"])
            moscow=store.preview(2,fromDate="2027-01-04",durationMinutes=30,stepMinutes=15)["suggestions"]
            self.assertEqual([x["startTime"] for x in moscow["slots"]],
                             ["09:00","09:15","09:30","09:45","10:00","10:15","10:30"])
            self.assertTrue(all(x["start"].endswith("+03:00") for x in moscow["slots"]))

    def test_invalid_backup_stays_untouched_and_restore_no_overwrite(self):
        raw=encode_backup({"schema":1,"revision":0,**workspace("Unconfigured/Region")})
        self.path.write_bytes(raw)
        before=self.checkpoint()
        with self.assertRaises(SlotError):
            decode_backup(raw)
        with self.assertRaises(StorageError):
            SlotStore(self.path)
        self.assertEqual(self.checkpoint(),before)
        payload=encode_backup(blank_state())
        with LocalFile(self.path) as target:
            with self.assertRaises(StorageError):
                target.write(payload,only_new=True)
        self.assertEqual(self.checkpoint(),before)
        other=self.path.with_name("Вторая приватная копия.json")
        with LocalFile(other) as target:
            target.write(payload,only_new=True)
        self.assertEqual(other.read_bytes(),payload)
        self.assertEqual(json.loads(other.read_bytes())["revision"],0)
        self.assertEqual(self.checkpoint(),before)


if __name__=="__main__":
    unittest.main()
