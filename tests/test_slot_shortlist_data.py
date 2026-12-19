"""Independent exact shortlist validation and actual read-only HTTP copy proof."""

from copy import deepcopy
from datetime import datetime, timedelta, timezone
import random
import unittest

from slot_data import MAX_SLOTS, WEEKDAYS, SlotError, list_zones, suggest
from slot_qa_support import SlotAcceptance
from slot_shortlist import build_shortlist
from test_slot_data import interval, query, rules, workspace


def as_pair(row):
    return {key:row[key] for key in ('start','end')}


def alternate(row,minutes=0,shift=0):
    zone = timezone(timedelta(minutes=minutes))
    return {key:(datetime.fromisoformat(row[key])+timedelta(minutes=shift)).astimezone(zone).isoformat(timespec='minutes')
            for key in ('start','end')}


def valid_scope():
    return workspace(weekly={'1':rules([('22:00','24:00')])}),query('2026-12-21',duration=30,step=30)


class ShortlistDataTests(unittest.TestCase):
    @unittest.skipUnless('Asia/Kathmandu' in list_zones(),'IANA timezone data unavailable')
    def test_equivalent_absolute_aliases_order_and_real_next_midnight(self):
        data = workspace('Asia/Kathmandu',{'1':rules([('23:00','24:00')])})
        opts = query('2026-12-21',duration=30,step=30)
        candidates = suggest(data,opts)['slots']
        chosen = [alternate(candidates[1],-210),alternate(candidates[0],60)]
        original = deepcopy((data,opts,chosen))
        result = build_shortlist(data,opts,chosen)
        self.assertEqual((result['count'],result['zone']),(2,'Asia/Kathmandu'))
        self.assertEqual(result['slots'],candidates)
        self.assertEqual(result['slots'][-1]['endTime'],'24:00')
        self.assertEqual(result['text'],(
            'Предлагаемое время: Asia/Kathmandu. Длительность: 30 мин.\n'
            '2026-12-21T23:00+05:45 → 2026-12-21T23:30+05:45\n'
            '2026-12-21T23:30+05:45 → 2026-12-22T00:00+05:45\n'
            'Выбор времени не является бронированием.\n'))
        self.assertEqual((data,opts,chosen),original)

    @unittest.skipUnless('Europe/Berlin' in list_zones(),'IANA timezone data unavailable')
    def test_repeated_fall_wall_times_cannot_be_chosen_even_with_explicit_offset(self):
        data = workspace('Europe/Berlin',{'7':rules([('01:00','05:00')])})
        opts = query('2026-10-25',duration=30,step=30)
        choose = [{'start':'2026-10-25T02:00Z','end':'2026-10-25T02:30Z'},
                  {'start':'2026-10-24T23:00Z','end':'2026-10-24T23:30Z'}]
        result = build_shortlist(data,opts,choose)
        self.assertEqual([slot['start'] for slot in result['slots']],['2026-10-25T01:00+02:00','2026-10-25T03:00+01:00'])
        for suffix in ('+02:00','+01:00'):
            with self.subTest(suffix=suffix),self.assertRaises(SlotError):
                build_shortlist(data,opts,[choose[0],{'start':'2026-10-25T02:00'+suffix,'end':'2026-10-25T02:30'+suffix}])

    def test_validation_duplicate_aliases_labels_wrong_grid_and_nonpositive(self):
        data,opts = valid_scope()
        shown = suggest(data,opts)['slots']
        first,second = map(as_pair,shown[:2])
        malformed = [[],[first],[first]*6,[first,first],[first,alternate(first,60)],
                     [first,{**second,'label':'Посторонняя метка'}],
                     [first,alternate(second,0,shift=1)],
                     [first,{**second,'start':'2026-12-20T23:30Z'}],
                     [first,{**second,'end':second['start']}],
                     [first,{**second,'start':'2026-12-21T22:30'}],
                     [first,{**second,'end':'2026-12-21T23:30+00:60'}]]
        for candidates in malformed:
            with self.subTest(candidates=candidates), self.assertRaises(SlotError):
                build_shortlist(data,opts,candidates)

    def test_true_slot_beyond_cap_not_selected_even_though_valid_in_narrow_scope(self):
        base = workspace(weekly={key:rules([('00:00','24:00')]) for key in WEEKDAYS})
        options = query('2026-12-21',duration=5,step=5,end='2027-01-03')
        all_known = suggest(base,options)
        self.assertEqual(all_known['total'],4032)
        self.assertEqual(len(all_known['slots']),MAX_SLOTS)
        first_hidden = datetime(2026,12,21,tzinfo=timezone.utc)+timedelta(minutes=MAX_SLOTS*5)
        hidden = {'start':first_hidden.isoformat(timespec='minutes'),
                  'end':(first_hidden+timedelta(minutes=5)).isoformat(timespec='minutes')}
        known = as_pair(all_known['slots'][-1])
        with self.assertRaises(SlotError):
            build_shortlist(base,options,[known,hidden])
        narrow = query(first_hidden.date().isoformat(),duration=5,step=5)
        self.assertTrue(any(as_pair(slot)==hidden for slot in suggest(base,narrow)['slots']))
        self.assertEqual(build_shortlist(base,narrow,[known,hidden])['count'],2)

    def test_seeded_reselection_projects_the_same_visible_pairs_only(self):
        rng = random.Random(801727)
        for i in range(64):
            data = workspace(weekly={'1':rules([('07:05','13:30'),('14:07','20:00')],[('10:15','11:07')])},
                             busy=[interval(f'2026-12-21T{7+i%8:02d}:15Z',f'2026-12-21T{8+i%8:02d}:21Z')])
            options = query('2026-12-21',duration=rng.randint(10,65),step=rng.randint(5,20))
            shown = suggest(data,options)['slots']
            wanted = sorted(rng.sample(list(range(len(shown))),k=rng.randint(2,5)))
            slots = [shown[index] for index in wanted]
            selection = [alternate(slot,rng.choice((-345,60,330))) for slot in slots]
            rng.shuffle(selection)
            with self.subTest(input=i):
                result = build_shortlist(data,options,selection)
                self.assertEqual(result['slots'],slots)
                self.assertEqual(result['count'],len(slots))
                self.assertEqual(result['text'].splitlines()[1:-1],[f"{slot['start']} → {slot['end']}" for slot in slots])
                self.assertNotIn('busy',str(result))


class ShortlistTransportTests(SlotAcceptance):
    def test_exact_text_attachment_stale_or_now_busy_unavailable_and_no_writes(self):
        data,opts = valid_scope()
        saved = self.cas('PUT','/api/workspace',data)
        first,second,_,last = self.cas('POST','/api/suggest',opts)['suggestions']['slots']
        scope = {'revision':saved['revision'],**opts,'selected':[as_pair(last),as_pair(first)]}
        checkpoint = self.app.disk()
        report = self.api('POST','/api/shortlist',scope)['shortlist']
        self.assertEqual(report['slots'],[first,last])
        self.assertIn('2026-12-22T00:00+00:00',report['text'])
        attachment = self.app.api('POST','/api/shortlist',{**scope,'format':'text'})
        self.assertEqual(attachment.status,200)
        self.assertIn('slot-lab-shortlist.txt',attachment.headers.get('content-disposition',''))
        self.assertIn('text/plain',attachment.headers.get('content-type',''))
        self.assertEqual(attachment.body,report['text'].encode('utf-8'))
        self.assertEqual(self.state(),saved)
        self.assertEqual(self.app.disk(),checkpoint)
        self.api('POST','/api/shortlist',{**scope,'format':'csv'},expect=400)
        self.assertEqual(self.app.disk(),checkpoint)
        changed = self.cas('PUT','/api/workspace',{**data,'busy':[interval('2026-12-21T23:30Z','2026-12-22T00:00Z')]})
        checkpoint = self.app.disk()
        stale = self.api('POST','/api/shortlist',{**scope,'format':'text'},expect=409)
        self.assertEqual(stale['error'],'stale')
        self.api('POST','/api/shortlist',{**scope,'revision':changed['revision']},expect=400)
        current = self.cas('POST','/api/shortlist',{**opts,'selected':[as_pair(first),as_pair(second)]})['shortlist']
        self.assertEqual(current['slots'],[first,second])
        self.assertEqual(self.app.disk(),checkpoint)
        self.app.stop()
        self.app.start()
        self.assertEqual(self.cas('POST','/api/shortlist',{**opts,'selected':[as_pair(first),as_pair(second)]})['shortlist'],current)
        self.assertEqual(self.app.disk(),checkpoint)
