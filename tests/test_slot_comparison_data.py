"""Independent second-zone instant conversion and optional-response immutability."""

from copy import deepcopy
from datetime import datetime
import random
import unittest
from zoneinfo import ZoneInfo

from slot_comparison import compare_shortlist
from slot_data import SlotError, list_zones, suggest
from slot_qa_support import SlotAcceptance
from slot_shortlist import build_shortlist
from test_slot_data import interval, query, rules, workspace


def as_pair(row):
    return {key:row[key] for key in ('start','end')}


def case(zone='UTC',date='2026-12-21',opening=('22:30','24:00'),duration=30,step=30):
    data=workspace(zone,exceptions=[{'date':date,**rules([opening])}])
    opts=query(date,duration,step)
    offered=suggest(data,opts)['slots']
    return data,opts,offered


def shortlist(data,opts,pairs):
    return build_shortlist(data,opts,[as_pair(s) for s in pairs])


class ComparisonData(unittest.TestCase):
    @unittest.skipUnless('Asia/Kathmandu' in list_zones(),'IANA tzdata unavailable')
    def test_quarter_hour_rollover_and_exact_generated_text_preserve_source(self):
        data,opts,slots=case(date='2024-02-29')
        source=shortlist(data,opts,[slots[-1],slots[0]])
        copy=deepcopy(source)
        result=compare_shortlist(source,'Asia/Kathmandu')
        self.assertEqual(source,copy)
        self.assertEqual({key:value for key,value in result.items() if key not in ('comparison','text')},
                         {key:value for key,value in copy.items() if key!='text'})
        expected={'zone':'Asia/Kathmandu','slots':[
            {'sourceStart':'2024-02-29T22:30+00:00','sourceEnd':'2024-02-29T23:00+00:00',
             'start':'2024-03-01T04:15+05:45','end':'2024-03-01T04:45+05:45'},
            {'sourceStart':'2024-02-29T23:30+00:00','sourceEnd':'2024-03-01T00:00+00:00',
             'start':'2024-03-01T05:15+05:45','end':'2024-03-01T05:45+05:45'}]}
        self.assertEqual(result['comparison'],expected)
        self.assertEqual(result['text'],(
            'Предлагаемое время: UTC и Asia/Kathmandu. Длительность: 30 мин.\n'
            '1. UTC: 2024-02-29T22:30+00:00 → 2024-02-29T23:00+00:00\n'
            '   Asia/Kathmandu: 2024-03-01T04:15+05:45 → 2024-03-01T04:45+05:45\n'
            '2. UTC: 2024-02-29T23:30+00:00 → 2024-03-01T00:00+00:00\n'
            '   Asia/Kathmandu: 2024-03-01T05:15+05:45 → 2024-03-01T05:45+05:45\n'
            'Выбор времени не является бронированием.\n'))

    @unittest.skipUnless('Australia/Lord_Howe' in list_zones(),'IANA tzdata unavailable')
    def test_fall_target_nominal_end_may_display_earlier_but_has_exact_utc(self):
        data,opts,slots=case(date='2026-04-04',opening=('14:50','15:30'),duration=10,step=10)
        plain=shortlist(data,opts,[slots[2],slots[0]])
        rows=compare_shortlist(plain,'Australia/Lord_Howe')['comparison']['slots']
        a,b=rows
        self.assertEqual((a['start'],a['end']),('2026-04-05T01:50+11:00','2026-04-05T01:30+10:30'))
        self.assertEqual((b['start'],b['end']),('2026-04-05T01:40+10:30','2026-04-05T01:50+10:30'))
        for row in rows:
            self.assertEqual(datetime.fromisoformat(row['start']),datetime.fromisoformat(row['sourceStart']))
            self.assertEqual(datetime.fromisoformat(row['end']),datetime.fromisoformat(row['sourceEnd']))
            self.assertEqual((datetime.fromisoformat(row['end'])-datetime.fromisoformat(row['start'])).total_seconds(),600)

    @unittest.skipUnless({'Europe/Berlin','Asia/Kathmandu'}<=set(list_zones()),'IANA tzdata unavailable')
    def test_non_utc_source_and_target_gap_keep_real_duration(self):
        data,opts,slots=case('Asia/Kathmandu','2026-03-29',('06:15','07:45'),30,30)
        result=compare_shortlist(shortlist(data,opts,slots[:2]),'Europe/Berlin')
        row=result['comparison']['slots'][0]
        self.assertEqual(row,{'sourceStart':'2026-03-29T06:15+05:45','sourceEnd':'2026-03-29T06:45+05:45',
                              'start':'2026-03-29T01:30+01:00','end':'2026-03-29T03:00+02:00'})
        self.assertEqual((datetime.fromisoformat(row['end'])-datetime.fromisoformat(row['start'])).total_seconds(),1800)

    def test_invalid_or_same_comparison_is_not_a_default_fallback(self):
        data,opts,slots=case()
        base=shortlist(data,opts,slots[:2])
        for zone in (None,'','UTC',' UTC','No/Provider_Found',True,15,{'value':'UTC'}):
            with self.subTest(zone=zone),self.assertRaises(SlotError):
                compare_shortlist(base,zone)
        self.assertNotIn('comparison',base)

    def test_two_zone_choices_match_independent_epoch_inversion(self):
        destinations=[key for key in ('Europe/Berlin','Australia/Lord_Howe','Asia/Kathmandu','America/St_Johns',
                                      'Pacific/Apia','Pacific/Kiritimati','Australia/Eucla') if key in list_zones()]
        if not destinations:
            self.skipTest('No IANA timezone data')
        days=['2000-01-01','2011-12-30','2024-02-29','2026-03-29','2026-04-04','2026-10-25','2099-12-31']
        rng=random.Random(931538)
        for i in range(63):
            day=days[i%len(days)]
            zone=destinations[(i+i//len(days))%len(destinations)]
            configuration,options,slots=case(date=day,opening=('00:00','24:00'),duration=rng.randint(10,110),step=rng.randint(5,60))
            source=shortlist(configuration,options,[slots[-1],slots[0],rng.choice(slots[1:-1])])
            comparison=compare_shortlist(source,zone)['comparison']
            expected=[]
            provider=ZoneInfo(zone)
            for row in source['slots']:
                start=datetime.fromtimestamp(datetime.fromisoformat(row['start']).timestamp(),provider)
                end=datetime.fromtimestamp(datetime.fromisoformat(row['end']).timestamp(),provider)
                expected.append({'sourceStart':row['start'],'sourceEnd':row['end'],
                                 'start':start.isoformat(timespec='minutes'),'end':end.isoformat(timespec='minutes')})
            with self.subTest(zone=zone,day=day):
                self.assertEqual(comparison,{'zone':zone,'slots':expected})
                self.assertTrue(all(set(r)=={'sourceStart','sourceEnd','start','end'} for r in comparison['slots']))


@unittest.skipUnless('Asia/Kathmandu' in list_zones(),'IANA tzdata unavailable')
class ComparisonTransport(SlotAcceptance):
    def test_optional_mode_does_not_change_default_bytes_stale_or_disk(self):
        config,opts,slots=case()
        saved=self.cas('PUT','/api/workspace',config)
        seed={'revision':saved['revision'],**opts,'selected':[as_pair(slots[-1]),as_pair(slots[0])]}
        checkpoint=self.app.disk()
        original=self.app.api('POST','/api/shortlist',seed)
        classic_file=self.app.api('POST','/api/shortlist',{**seed,'format':'text'})
        self.assertEqual(original.status,200)
        self.assertEqual(classic_file.status,200)
        self.assertNotIn('comparison',original.json()['shortlist'])
        expanded={**seed,'comparisonZone':'Asia/Kathmandu'}
        picked=self.api('POST','/api/shortlist',expanded)['shortlist']
        self.assertEqual(picked,compare_shortlist(original.json()['shortlist'],'Asia/Kathmandu'))
        attached=self.app.api('POST','/api/shortlist',{**expanded,'format':'text'})
        self.assertEqual(attached.status,200)
        self.assertEqual(attached.body,picked['text'].encode('utf-8'))
        self.assertEqual(self.app.api('POST','/api/shortlist',seed).body,original.body)
        self.assertEqual(self.app.api('POST','/api/shortlist',{**seed,'format':'text'}).body,classic_file.body)
        for bad in (None,'','UTC','Not/Installed'):
            invalid=self.api('POST','/api/shortlist',{**seed,'comparisonZone':bad},expect=400)
            self.assertEqual(invalid['error'],'invalid')
        self.assertEqual(self.app.disk(),checkpoint)
        self.app.stop(); self.app.start()
        self.assertEqual(self.api('POST','/api/shortlist',expanded)['shortlist'],picked)
        self.assertEqual(self.app.disk(),checkpoint)
        self.cas('PUT','/api/workspace',{**config,'busy':[interval('2026-12-21T23:30Z','2026-12-22T00:00Z')]})
        after=self.app.disk()
        stale=self.api('POST','/api/shortlist',{**expanded,'format':'text'},expect=409)
        self.assertEqual(stale['error'],'stale')
        blocked=self.cas('POST','/api/shortlist',{**opts,'selected':seed['selected'],'comparisonZone':'Asia/Kathmandu'},expect=400)
        self.assertEqual(blocked['error'],'invalid')
        self.assertEqual(self.app.disk(),after)
