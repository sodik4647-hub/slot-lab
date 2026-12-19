"""Independent Slot Lab diagnosis precedence, exact nearby windows and HTTP."""

from copy import deepcopy
import unittest

from slot_data import SlotError, list_zones, suggest
from slot_diagnosis import diagnose
from slot_qa_support import SlotAcceptance
from test_slot_data import interval, query, rules, workspace


def requested(date='2026-12-21',at='09:00',duration=15,step=15):
    return {'date':date,'startTime':at,'durationMinutes':duration,'stepMinutes':step}


def clock(minute):
    return f'{minute//60:02d}:{minute%60:02d}'


def minutes(text):
    h,m = map(int,text.split(':'))
    return h*60+m


class DiagnosisReasonData(unittest.TestCase):
    def test_outside_then_ends_after_separate_from_offgrid_break_and_busy(self):
        data = workspace('UTC',{'1':rules([('09:00','11:00')],[('09:45','10:15')]),'2':rules([('09:00','11:00')])},
                         [{'date':'2026-12-22',**rules()}],
                         [interval('2026-12-21T09:42Z','2026-12-21T10:30Z')])
        source = deepcopy(data)
        reasons = {'08:59':'outside_opening','10:50':'ends_after_opening','09:47':'off_grid',
                   '10:00':'break','10:15':'busy','10:30':'available','11:00':'outside_opening'}
        sent = suggest(data,query('2026-12-21',duration=15,step=15))['slots']
        for start,reason in reasons.items():
            with self.subTest(start=start):
                answer = diagnose(data,requested(at=start))
                self.assertEqual(answer['status'],reason)
                if reason=='available':
                    self.assertEqual(answer['slot'],next(slot for slot in sent if slot['startTime']==start))
                    self.assertEqual(answer['nearest'],[])
                else:
                    self.assertIsNone(answer['slot'])
                    self.assertTrue(all(slot in sent for slot in answer['nearest']))
        closed = diagnose(data,requested('2026-12-22'))
        self.assertEqual((closed['rule'],closed['status'],closed['slot'],closed['nearest']),('exception','closed',None,[]))
        self.assertEqual(data,source)

    def test_nearest_ties_are_earlier_local_and_cross_midnight_is_not_truncated(self):
        data=workspace(weekly={'1':rules([('09:00','11:00'),('23:00','24:00')])},
                       busy=[interval('2026-12-21T10:00Z','2026-12-21T10:15Z')])
        answer = diagnose(data,requested(at='10:00'))
        self.assertEqual([x['startTime'] for x in answer['nearest']],['09:45','10:15','09:30'])
        self.assertEqual(answer['status'],'busy')
        at_midnight = diagnose(data,requested(at='23:30',duration=30,step=30))
        self.assertEqual(at_midnight['endTime'],'24:00')
        self.assertEqual(at_midnight['slot']['end'],'2026-12-22T00:00+00:00')
        over = diagnose(data,requested(at='23:45',duration=30,step=30))
        self.assertIsNone(over['endTime'])
        self.assertEqual(over['status'],'ends_after_opening')
        self.assertTrue(all(slot['date']=='2026-12-21' for slot in over['nearest']))
        for kwargs in ({'startTime':'24:00'},{'stepMinutes':True},{'durationMinutes':4},
                       {'date':'2026-02-29'},{'extra':'not accepted'}):
            with self.subTest(kwargs=kwargs),self.assertRaises(SlotError):
                diagnose(data,{**requested(),**kwargs})

    @unittest.skipUnless('Europe/Berlin' in list_zones(),'IANA tzdata unavailable')
    def test_dst_start_before_end_then_real_elapsed_and_unsafe_whole_day(self):
        data = workspace('Europe/Berlin',{'7':rules([('00:00','06:00')])})
        for key,prefix,offset in (('2026-03-29','nonexistent','+02:00'),('2026-10-25','ambiguous','+01:00')):
            with self.subTest(day=key):
                self.assertEqual(diagnose(data,requested(key,'02:07',15,30))['status'],prefix+'_start')
                self.assertEqual(diagnose(data,requested(key,'01:45',30,30))['status'],prefix+'_end')
                mismatch = diagnose(data,requested(key,'01:30',120,15))
                self.assertEqual(mismatch['status'],'elapsed_mismatch')
                self.assertIsNone(mismatch['slot'])
                result = diagnose(data,requested(key,'03:00',30,30))
                self.assertTrue(result['slot']['start'].endswith(offset))
                self.assertEqual(result['status'],'available')
        bad = workspace('Europe/Berlin',{'7':rules([('01:00','05:00')],[('02:07','03:07')])})
        outside_but_day_unsafe = diagnose(bad,requested('2026-10-25','23:59'))
        self.assertEqual(outside_but_day_unsafe['status'],'dst_unavailable')
        self.assertEqual(outside_but_day_unsafe['nearest'],[])

    @unittest.skipUnless('Australia/Lord_Howe' in list_zones(),'IANA tzdata unavailable')
    def test_non_hour_transition_and_nearest_never_lies_about_offsets(self):
        data = workspace('Australia/Lord_Howe',{'7':rules([('00:30','03:30')])})
        fall = diagnose(data,requested('2026-04-05','01:20',20,10))
        self.assertEqual(fall['status'],'ambiguous_end')
        self.assertIsNone(fall['slot'])
        sure = suggest(data,query('2026-04-05',20,10))['slots']
        self.assertTrue(all(item in sure for item in fall['nearest']))
        spring = diagnose(data,requested('2026-10-04','02:10',30,10))
        self.assertEqual(spring['status'],'nonexistent_start')
        self.assertTrue(all('2026-10-04'==slot['date'] for slot in spring['nearest']))

    def test_many_single_starts_iff_normal_grid_and_nearest_matches_exact_scope(self):
        cases=[('UTC','2026-12-21')]
        if 'Europe/Berlin' in list_zones():
            cases.extend([('Europe/Berlin','2026-03-29'),('Europe/Berlin','2026-10-25')])
        for name,day in cases:
            data = workspace(name,exceptions=[{'date':day,**rules([('00:15','07:00')],[('04:17','04:33')])}],
                             busy=[interval(day+'T04:50+01:00',day+'T05:10+01:00')])
            for duration,step in ((10,5),(30,17),(45,15),(120,60)):
                rows = suggest(data,query(day,duration,step))['slots']
                offered = {row['startTime']:row for row in rows}
                for minute in sorted(set(range(0,421,11)) | {minutes(at) for at in offered}):
                    key = clock(minute)
                    verdict = diagnose(data,requested(day,key,duration,step))
                    with self.subTest(name=name,date=day,key=key,duration=duration,step=step):
                        self.assertEqual(verdict['status']=='available',key in offered)
                        self.assertEqual(verdict['slot'],offered.get(key))
                        expected = [] if key in offered else sorted(rows,key=lambda x:(abs(minutes(x['startTime'])-minute),x['startTime']))[:3]
                        self.assertEqual(verdict['nearest'],expected)


class DiagnosisTransportTests(SlotAcceptance):
    def test_visible_category_only_live_revisions_and_reopen_no_writes(self):
        data=workspace('UTC',{'1':rules([('09:00','10:30')])},
                       busy=[interval('2026-12-21T09:07Z','2026-12-21T09:44Z')])
        saved = self.cas('PUT','/api/workspace',data)
        checkpoint = self.app.disk()
        selected = requested(at='09:15')
        payload = self.cas('POST','/api/diagnose',selected)
        self.assertEqual(payload['revision'],saved['revision'])
        report = payload['diagnosis']
        self.assertEqual((report['status'],report['slot']),('busy',None))
        self.assertEqual([x['startTime'] for x in report['nearest']],['09:45','10:00','10:15'])
        self.assertNotIn('09:07',str(report))
        self.assertNotIn('09:44',str(report))
        self.assertEqual(self.app.disk(),checkpoint)
        self.cas('POST','/api/diagnose',{**selected,'format':'csv'},expect=400)
        self.cas('POST','/api/diagnose',selected,rev=saved['revision']-1,expect=409)
        self.assertEqual(self.app.disk(),checkpoint)
        self.app.stop(); self.app.start()
        self.assertEqual(self.cas('POST','/api/diagnose',selected),payload)
        self.assertEqual(self.app.disk(),checkpoint)
        previous = self.cas('PUT','/api/workspace',{**data,'busy':[]})
        checkpoint = self.app.disk()
        stale = self.cas('POST','/api/diagnose',selected,rev=saved['revision'],expect=409)
        self.assertEqual(stale['error'],'stale')
        fresh = self.cas('POST','/api/diagnose',selected,rev=previous['revision'])['diagnosis']
        self.assertEqual(fresh['status'],'available')
        self.assertEqual(fresh['nearest'],[])
        self.assertEqual(self.app.disk(),checkpoint)
