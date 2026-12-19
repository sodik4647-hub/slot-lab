"""Independent exact manual Busy endpoint choices and actual HTTP behavior."""

from datetime import date, timezone
import unittest
from zoneinfo import ZoneInfo

from slot_busy import resolve_busy
from slot_data import SlotError, list_zones, normalize_config
from slot_qa_support import SlotAcceptance
from test_slot_data import interval, rules, workspace
from test_slot_oracle_data import utc_wall_images


def times(day='2026-10-25', start='02:50', end='02:10', end_day=None):
    return {'startDate':day,'startTime':start,'endDate':end_day or day,'endTime':end}


def choice(local,utc,offset):
    return {'local':local,'utc':utc,'offset':offset}


class BusyWallData(unittest.TestCase):
    @unittest.skipUnless('Europe/Berlin' in list_zones(),'IANA tzdata unavailable')
    def test_fold_pairs_independent_sorted_actual_time_and_explicit_save_order(self):
        data = resolve_busy('Europe/Berlin',times())
        start,end = data['start'],data['end']
        self.assertEqual((start['status'],end['status']),('ambiguous','ambiguous'))
        self.assertEqual(start['choices'],[choice('2026-10-25T02:50+02:00','2026-10-25T00:50Z','+02:00'),
                                          choice('2026-10-25T02:50+01:00','2026-10-25T01:50Z','+01:00')])
        self.assertEqual(end['choices'],[choice('2026-10-25T02:10+02:00','2026-10-25T00:10Z','+02:00'),
                                        choice('2026-10-25T02:10+01:00','2026-10-25T01:10Z','+01:00')])
        actual = interval(start['choices'][0]['utc'],end['choices'][1]['utc'])
        self.assertEqual(normalize_config(workspace(busy=[actual]))['busy'],[actual])
        opposite = interval(start['choices'][1]['utc'],end['choices'][0]['utc'])
        with self.assertRaises(SlotError):
            normalize_config(workspace(busy=[opposite]))

    @unittest.skipUnless('Europe/Berlin' in list_zones(),'IANA tzdata unavailable')
    def test_gap_is_empty_but_other_endpoint_remains_exact(self):
        answer = resolve_busy('Europe/Berlin',times('2026-03-29','02:30','03:15'))
        self.assertEqual(answer['start'],{'date':'2026-03-29','time':'02:30','status':'nonexistent','choices':[]})
        self.assertEqual(answer['end'],{'date':'2026-03-29','time':'03:15','status':'unique',
                                       'choices':[choice('2026-03-29T03:15+02:00','2026-03-29T01:15Z','+02:00')]})

    @unittest.skipUnless('Australia/Lord_Howe' in list_zones(),'IANA tzdata unavailable')
    def test_lord_howe_fold_separation_is_30_minutes_not_one_hour(self):
        fall = resolve_busy('Australia/Lord_Howe',times('2026-04-05','01:45','02:00'))
        self.assertEqual(fall['start']['choices'],[choice('2026-04-05T01:45+11:00','2026-04-04T14:45Z','+11:00'),
                                                choice('2026-04-05T01:45+10:30','2026-04-04T15:15Z','+10:30')])
        self.assertEqual(fall['end']['choices'],[choice('2026-04-05T02:00+10:30','2026-04-04T15:30Z','+10:30')])
        spring = resolve_busy('Australia/Lord_Howe',times('2026-10-04','02:15','02:35'))
        self.assertEqual(spring['start']['status'],'nonexistent')
        self.assertEqual(spring['end']['choices'],[choice('2026-10-04T02:35+11:00','2026-10-03T15:35Z','+11:00')])

    @unittest.skipUnless('Pacific/Apia' in list_zones() and 'Asia/Kathmandu' in list_zones(),'IANA tzdata unavailable')
    def test_skipped_date_and_quarter_hour_offset_to_previous_utc_date(self):
        apia = resolve_busy('Pacific/Apia',times('2011-12-30','12:00','12:00','2011-12-31'))
        self.assertEqual(apia['start']['status'],'nonexistent')
        self.assertEqual(apia['start']['choices'],[])
        self.assertEqual(apia['end']['choices'],[choice('2011-12-31T12:00+14:00','2011-12-30T22:00Z','+14:00')])
        ktm = resolve_busy('Asia/Kathmandu',times('2026-12-21','00:15','09:00'))
        self.assertEqual(ktm['start']['choices'],[choice('2026-12-21T00:15+05:45','2026-12-20T18:30Z','+05:45')])
        self.assertEqual(ktm['end']['choices'],[choice('2026-12-21T09:00+05:45','2026-12-21T03:15Z','+05:45')])

    def test_exact_input_scope_and_independent_utc_reversed_or_equal(self):
        malformed = [{'zone':'UTC'},{'startDate':'1999-12-31'},{'endDate':'2100-01-01'},
                     {'startDate':'2026-02-29'},{'endTime':'24:00'},{'startTime':'24:00'},
                     {'startTime':'9:00'},{'endTime':False},{'startTime':'08:00Z'},{'endTime':'08:00:00'}]
        for extra in malformed:
            with self.subTest(extra=extra),self.assertRaises(SlotError):
                resolve_busy('UTC',{**times(),**extra})
        with self.assertRaises(SlotError):
            resolve_busy('No/Such_Zone',times())
        result = resolve_busy('UTC',times('2024-02-29','13:00','13:00','2024-02-28'))
        self.assertEqual(result['start']['status'],'unique')
        self.assertEqual(result['end']['status'],'unique')
        self.assertEqual(result['end']['choices'][0]['utc'],'2024-02-28T13:00Z')
        same = resolve_busy('UTC',times('2000-01-01','00:00','00:00'))
        self.assertEqual(same['start'],same['end'])

    def test_exact_choices_match_independent_utc_minute_inversion(self):
        candidates=[('UTC','2000-01-01'),('Europe/Berlin','2026-03-29'),('Europe/Berlin','2026-10-25'),
                    ('Australia/Lord_Howe','2026-04-05'),('Australia/Lord_Howe','2026-10-04'),
                    ('Pacific/Apia','2011-12-30'),('Asia/Kathmandu','2024-02-29'),
                    ('America/St_Johns','2026-11-01'),('Australia/Eucla','2099-12-31')]
        exercised=0
        for name,key in candidates:
            if name not in list_zones():
                continue
            provider=ZoneInfo(name) if name!='UTC' else timezone.utc
            expected=utc_wall_images(date.fromisoformat(key),name) if name!='UTC' else None
            for a,b in [(0,1439),(75,96),(100,120),(123,149),(160,172),(180,210),(240,1341),(600,960)]:
                answer=resolve_busy(name,times(key,f'{a//60:02d}:{a%60:02d}',f'{b//60:02d}:{b%60:02d}'))
                for field,n in (('start',a),('end',b)):
                    with self.subTest(name=name,date=key,field=field,minutes=n):
                        observed=answer[field]
                        if name=='UTC':
                            want = [choice(f'{key}T{observed["time"]}+00:00',f'{key}T{observed["time"]}Z','+00:00')]
                        else:
                            want=[]
                            for instant in expected[n]:
                                wall=instant.astimezone(provider).isoformat(timespec='minutes')
                                want.append(choice(wall,instant.isoformat(timespec='minutes').replace('+00:00','Z'),wall[16:]))
                        self.assertEqual(observed['choices'],want)
                        self.assertEqual(observed['status'],('nonexistent','unique','ambiguous')[len(want)])
                        exercised+=1
        self.assertGreaterEqual(exercised,16)


@unittest.skipUnless({'Europe/Berlin','Asia/Kathmandu'}<=set(list_zones()),'IANA tzdata unavailable')
class BusyWallTransport(SlotAcceptance):
    def test_actual_case_validation_only_explicit_write_and_zone_stale(self):
        data=workspace('Europe/Berlin',{'7':rules([('01:00','05:00')])})
        saved=self.cas('PUT','/api/workspace',data)
        checkpoint=self.app.disk()
        requested=times()
        mapped=self.cas('POST','/api/busy/resolve',requested)
        self.assertEqual(mapped['revision'],saved['revision'])
        output=mapped['resolution']
        self.assertEqual([o['offset'] for o in output['start']['choices']],['+02:00','+01:00'])
        self.assertEqual([o['offset'] for o in output['end']['choices']],['+02:00','+01:00'])
        self.cas('POST','/api/busy/resolve',{**requested,'zone':'UTC'},expect=400)
        self.cas('POST','/api/busy/resolve',{**requested,'startTime':'24:00'},expect=400)
        self.assertEqual(self.app.disk(),checkpoint)
        self.assertEqual(self.state(),saved)
        invalid=interval(output['start']['choices'][1]['utc'],output['end']['choices'][0]['utc'])
        self.cas('PUT','/api/workspace',{**data,'busy':[invalid]},expect=400)
        self.assertEqual(self.app.disk(),checkpoint)
        explicit=interval(output['start']['choices'][0]['utc'],output['end']['choices'][1]['utc'])
        after=self.cas('PUT','/api/workspace',{**data,'busy':[explicit]})
        self.assertEqual(after['busy'],[explicit])
        self.assertEqual(after['revision'],saved['revision']+1)
        checkpoint=self.app.disk()
        prev=self.cas('POST','/api/busy/resolve',requested,rev=saved['revision'],expect=409)
        self.assertEqual(prev['error'],'stale')
        self.assertEqual(self.app.disk(),checkpoint)
        active=self.cas('PUT','/api/workspace',{**data,'zone':'Asia/Kathmandu','busy':[explicit]})
        checkpoint=self.app.disk()
        newer=self.cas('POST','/api/busy/resolve',requested)
        self.assertEqual(newer['resolution']['zone'],'Asia/Kathmandu')
        self.assertEqual(newer['resolution']['start']['choices'][0]['offset'],'+05:45')
        self.assertEqual(newer['resolution']['end']['status'],'unique')
        self.assertEqual(active['busy'],[explicit])
        self.assertEqual(self.app.disk(),checkpoint)
        self.app.stop(); self.app.start()
        self.assertEqual(self.cas('POST','/api/busy/resolve',requested),newer)
        self.assertEqual(self.app.disk(),checkpoint)
