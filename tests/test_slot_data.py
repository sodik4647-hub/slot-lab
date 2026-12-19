"""Independent Slot Lab bounds, UTC boundaries, IANA edges and CSV data."""

from copy import deepcopy
import csv
from datetime import datetime
import io
import unittest

from slot_data import (CSV_FIELDS, MAX_SLOTS, WEEKDAYS, SlotError, export_csv,
                       list_zones, normalize_config, normalize_options, suggest)


def interval(start,end):
    return {'start':start,'end':end}


def rules(openings=(),breaks=()):
    return {'openings':[interval(*item) for item in openings], 'breaks':[interval(*item) for item in breaks]}


def workspace(zone='UTC', weekly=None, exceptions=(),busy=()):
    week = {key:rules() for key in WEEKDAYS}
    week.update(weekly or {})
    return {'zone':zone,'weekly':week,'exceptions':list(exceptions),'busy':list(busy)}


def query(day='2026-12-21',duration=30,step=15,end=None):
    return {'fromDate':day,'durationMinutes':duration,'stepMinutes':step,**({'toDate':end} if end else {})}


def available(result):
    return [slot['startTime'] for slot in result['slots']]


class StrictInputTests(unittest.TestCase):
    def test_normalization_is_idempotent_and_offsets_keep_actual_interval(self):
        data = workspace('UTC',{'1':rules([('10:00','13:00'),('08:00','10:00')],[('10:30','11:30')])},
                         [{'date':'2026-12-21',**rules([('09:00','14:00')])}],
                         [interval('2026-12-21T09:30+05:45','2026-12-21T07:00Z'),
                          interval('2026-12-20T23:45-03:30','2026-12-21T03:45Z')])
        original = deepcopy(data)
        cleaned = normalize_config(data)
        self.assertEqual(normalize_config(cleaned),cleaned)
        self.assertEqual(cleaned['weekly']['1']['openings'],[interval('08:00','10:00'),interval('10:00','13:00')])
        self.assertEqual(cleaned['busy'],[interval('2026-12-21T03:15Z','2026-12-21T03:45Z'),
                                         interval('2026-12-21T03:45Z','2026-12-21T07:00Z')])
        self.assertEqual(data,original)
        self.assertIn('UTC',list_zones())

    def test_rule_closed_duplicates_caps_and_unrecognized_zone_fail(self):
        malformed = [workspace('../Europe/Berlin'),workspace('Not/A_Zone'),
                     workspace(weekly={'1':rules([('09:00','10:00'),('09:30','11:00')])}),
                     workspace(weekly={'1':rules([('24:00','24:00')])}),
                     workspace(weekly={'1':rules([('10:00','09:00')])}),
                     workspace(weekly={'1':rules([], [('09:00','10:00')])}),
                     workspace(weekly={'1':rules([(f'{i:02d}:00',f'{i:02d}:05') for i in range(9)])}),
                     workspace(exceptions=[{'date':'2026-12-21',**rules()},{'date':'2026-12-21',**rules()}]),
                     workspace(busy=[interval('2026-12-21T10:00','2026-12-21T11:00Z')]),
                     workspace(busy=[interval('2026-12-21T10:00+05:60','2026-12-21T11:00Z')]),
                     workspace(busy=[interval('2026-12-21T10:00+00:00','2026-12-21T10:00Z')]),
                     workspace(busy=[interval('0001-01-01T00:00+01:00','2026-12-21T11:00Z')]),
                     workspace(busy=[interval('2026-12-21T10:00Z','2026-12-21T10:30Z'),
                                     interval('2026-12-21T11:00+01:00','2026-12-21T11:30+01:00')])]
        for data in malformed:
            with self.subTest(case=repr(data)[:160]),self.assertRaises(SlotError):
                normalize_config(data)

    def test_query_defaults_ranges_and_bool_rejected(self):
        exact = normalize_options({'fromDate':'2026-12-21','durationMinutes':30})
        self.assertEqual(exact,query(step=15,end='2026-12-21'))
        for payload in (query(day='1999-12-31'),query(day='2100-01-01'),query(day='2026-02-29'),
                        query(end='2026-12-20'),query(end='2027-01-04'),query(duration=True),
                        query(duration=481),query(step=4),query(step=121),query(step=15.0)):
            with self.subTest(payload=payload),self.assertRaises(SlotError):
                normalize_options(payload)
        self.assertEqual(normalize_options(query('2024-02-29',end='2024-03-13'))['toDate'],'2024-03-13')


class SuggestionTests(unittest.TestCase):
    @unittest.skipUnless('Asia/Kathmandu' in list_zones(),'IANA tzdata unavailable')
    def test_quarter_hour_zone_touching_busy_and_full_rule_replacement(self):
        data = workspace('Asia/Kathmandu',{'1':rules([('09:00','12:00')],[('10:15','10:45')]),
                                           '2':rules([('09:00','12:00')],[('10:15','10:45')])},
                         [{'date':'2026-12-22',**rules()}],
                         [interval('2026-12-21T03:15Z','2026-12-21T03:45Z'),
                          interval('2026-12-21T09:30+05:45','2026-12-21T10:00+05:45')])
        original = deepcopy(data)
        answer = suggest(data,query(end='2026-12-22'))
        self.assertEqual(available(answer),['10:45','11:00','11:15','11:30'])
        self.assertEqual(answer['slots'][0]['start'],'2026-12-21T10:45+05:45')
        self.assertEqual(answer['slots'][-1]['end'],'2026-12-21T12:00+05:45')
        self.assertEqual(answer['days'],[
            {'date':'2026-12-21','rule':'weekly','status':'available','count':4,'skippedDst':0},
            {'date':'2026-12-22','rule':'exception','status':'closed','count':0,'skippedDst':0},
        ])
        self.assertEqual(data,original)

    def test_step_is_anchored_to_each_opening_and_midnight_is_real_next_date(self):
        base = workspace(weekly={'1':rules([('09:07','09:47'),('10:03','10:36'),('23:30','24:00')])})
        result = suggest(base,query(duration=20,step=15))
        self.assertEqual(available(result),['09:07','09:22','10:03','23:30'])
        overnight = suggest(base,query(duration=30,step=15))
        end = overnight['slots'][-1]
        self.assertEqual((end['startTime'],end['endTime'],end['end']),('23:30','24:00','2026-12-22T00:00+00:00'))
        self.assertEqual(overnight['zone'],'UTC')

    @unittest.skipUnless('Europe/Berlin' in list_zones(),'IANA tzdata unavailable')
    def test_berlin_missing_or_repeated_minutes_never_mislabel_real_elapsed(self):
        base = workspace('Europe/Berlin',{'7':rules([('01:00','05:00')])})
        for day,offset_at_one,offset_at_three in (('2026-03-29','+01:00','+02:00'),('2026-10-25','+02:00','+01:00')):
            with self.subTest(day=day):
                actual = suggest(base,query(day,duration=30,step=30))
                self.assertEqual(available(actual),['01:00','03:00','03:30','04:00','04:30'])
                self.assertEqual(actual['days'][0]['skippedDst'],3)
                self.assertTrue(actual['slots'][0]['start'].endswith(offset_at_one))
                self.assertTrue(actual['slots'][1]['start'].endswith(offset_at_three))
        # Endpoints at 01:00 and 03:00 are individually unique, but actual
        # duration is 60min spring / 180min autumn; not the requested 120min.
        for day in ('2026-03-29','2026-10-25'):
            crossing = suggest(base,query(day,duration=120,step=60))
            self.assertNotIn('01:00',available(crossing))
            self.assertIn('03:00',available(crossing))

    @unittest.skipUnless('Europe/Berlin' in list_zones(),'IANA tzdata unavailable')
    def test_invalid_break_boundary_marks_whole_day_instead_of_ignoring_the_break(self):
        config = workspace('Europe/Berlin',{'7':rules([('01:00','05:00')],[('02:15','03:30')])},
                           [{'date':'2026-03-29',**rules([('04:00','06:00')])}])
        fall = suggest(config,query('2026-10-25'))
        self.assertEqual(fall['days'][0],{'date':'2026-10-25','rule':'weekly','status':'dst_unavailable','count':0,'skippedDst':0})
        self.assertEqual(fall['slots'],[])
        spring = suggest(config,query('2026-03-29'))
        self.assertEqual(spring['days'][0]['rule'],'exception')
        self.assertIn('04:00',available(spring))

    @unittest.skipUnless('Australia/Lord_Howe' in list_zones(),'IANA tzdata unavailable')
    def test_lord_howe_half_hour_transitions_are_not_assumed_to_be_an_hour(self):
        data = workspace('Australia/Lord_Howe',{'7':rules([('00:30','03:30')])})
        earlier = suggest(data,query('2026-04-05',30,30))
        self.assertEqual(available(earlier),['00:30','02:00','02:30','03:00'])
        self.assertEqual(earlier['days'][0]['skippedDst'],2)
        self.assertTrue(earlier['slots'][0]['start'].endswith('+11:00'))
        self.assertTrue(earlier['slots'][-1]['start'].endswith('+10:30'))
        later = suggest(data,query('2026-10-04',30,30))
        self.assertEqual(available(later),['00:30','01:00','02:30','03:00'])
        self.assertEqual(later['days'][0]['skippedDst'],2)
        self.assertTrue(later['slots'][-1]['start'].endswith('+11:00'))

    @unittest.skipUnless('Pacific/Apia' in list_zones(),'IANA tzdata unavailable')
    def test_skipped_date_and_overnight_busy_preserve_other_days(self):
        data = workspace('Pacific/Apia',{key:rules([('10:00','11:00')]) for key in ('4','5','6')})
        result = suggest(data,query('2011-12-29',30,30,end='2011-12-31'))
        self.assertEqual([(r['date'],r['status'],r['count']) for r in result['days']], [
            ('2011-12-29','available',2),('2011-12-30','dst_unavailable',0),('2011-12-31','available',2)])
        self.assertTrue(result['slots'][0]['start'].endswith('-10:00'))
        self.assertTrue(result['slots'][-1]['start'].endswith('+14:00'))
        overnight = workspace('UTC',{key:rules([('00:00','01:00'),('23:00','24:00')]) for key in ('1','2')},
                              busy=[interval('2026-12-21T23:30Z','2026-12-22T00:30Z')])
        dates = suggest(overnight,query('2026-12-21',30,30,end='2026-12-22'))
        self.assertIn(('2026-12-21','23:00'),[(r['date'],r['startTime']) for r in dates['slots']])
        self.assertNotIn(('2026-12-21','23:30'),[(r['date'],r['startTime']) for r in dates['slots']])
        self.assertNotIn(('2026-12-22','00:00'),[(r['date'],r['startTime']) for r in dates['slots']])
        self.assertIn(('2026-12-22','00:30'),[(r['date'],r['startTime']) for r in dates['slots']])

    def test_full_range_counts_all_but_returns_at_most_cap_and_literal_csv(self):
        full = workspace(weekly={key:rules([('00:00','24:00')]) for key in WEEKDAYS})
        actual = suggest(full,query('2026-12-21',5,5,end='2027-01-03'))
        self.assertTrue(actual['truncated'])
        self.assertEqual((actual['total'],len(actual['slots']),len(actual['days'])),(4032,MAX_SLOTS,14))
        self.assertTrue(all(item['count']==288 for item in actual['days']))
        stamps = [datetime.fromisoformat(slot['start']) for slot in actual['slots']]
        self.assertEqual(stamps,sorted(stamps))
        export = export_csv(actual)
        self.assertTrue(export.startswith('\ufeff'))
        parsed = list(csv.DictReader(io.StringIO(export[1:])))
        self.assertEqual(tuple(parsed[0]),CSV_FIELDS)
        self.assertEqual(parsed[0],{**actual['slots'][0],'zone':'UTC'})
        self.assertEqual(len(parsed),MAX_SLOTS)
        # Defensive output encoding of a test-only arbitrary label; user zone
        # validation cannot produce an arbitrary formula-like name.
        opened = export_csv({**actual,'zone':'\u200b=Этикетка','slots':actual['slots'][:1]})
        [entry] = list(csv.DictReader(io.StringIO(opened[1:])))
        self.assertEqual(entry['zone'],"'\u200b=Этикетка")
