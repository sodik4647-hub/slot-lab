"""Independent minute-occupancy and UTC-inversion stdlib oracles."""

from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
import random
import unittest
from zoneinfo import ZoneInfo

from slot_data import list_zones, suggest
from test_slot_data import interval, query, rules, workspace


def hhmm(minutes):
    return f'{minutes//60:02d}:{minutes%60:02d}'


def offsets(value):
    return int(value[:2])*60+int(value[3:])


class MinuteOccupancyOracle(unittest.TestCase):
    def test_seeded_closed_replaced_and_intersecting_grids(self):
        start = date(2026,12,28)
        origin = datetime.combine(start,time(),timezone.utc)
        picker = random.Random(389177)
        known = [('UTC',0),('Asia/Kathmandu',345),('Europe/Berlin',60)]
        known = [(name,offset) for name,offset in known if name in list_zones()]
        offered = blocked = closed = 0
        for index in range(96):
            name,offset = known[index%len(known)]
            days = picker.randint(2,7)
            duration,step = picker.randint(5,70),picker.randint(5,25)
            timeline = set()
            for i in range(picker.randint(0,20)):
                a = picker.randint(-180,days*1440)
                b = a+picker.randint(1,370)
                timeline.add((a,b))
            busy = []
            for a,b in sorted(timeline):
                display = timezone(timedelta(minutes=picker.choice((-330,0,120,345))))
                shown = [(origin+timedelta(minutes=value)).astimezone(display).isoformat(timespec='minutes') for value in (a,b)]
                busy.append(interval(*shown))
            explicit_busy = {t for a,b in timeline for t in range(a,b)}
            week,exceptions = {},[]
            conditions = {}
            for n in range(days):
                when = start+timedelta(days=n)
                early,late = picker.randint(400,540),picker.randint(860,1040)
                opens = [(early,early+picker.randint(20,190)),(late,late+picker.randint(30,200))]
                pauses = [(520,520+picker.randint(1,70)),(1010,1010+picker.randint(1,55))]
                week[str(when.isoweekday())]=rules([(hhmm(a),hhmm(b)) for a,b in reversed(opens)],
                                                   [(hhmm(a),hhmm(b)) for a,b in reversed(pauses)])
                source='weekly'
                if picker.random()<.30:
                    source='exception'
                    if picker.getrandbits(1):
                        opens,pauses = [],[]
                    else:
                        opens,pauses = [(540,660)],[(565,575)]
                    exceptions.append({'date':when.isoformat(),**rules([(hhmm(a),hhmm(b)) for a,b in opens],
                                                                        [(hhmm(a),hhmm(b)) for a,b in pauses])})
                conditions[when.isoformat()] = n,opens,pauses,source
            config = workspace(name,week,list(reversed(exceptions)),list(reversed(busy)))
            result = suggest(config,query(start.isoformat(),duration,step,end=(start+timedelta(days=days-1)).isoformat()))
            expected_rows,expected_days = [],[]
            for key,(n,opens,pauses,source) in conditions.items():
                absent = {minute for a,b in pauses for minute in range(a,b)}
                count=0
                for a,b in opens:
                    for minute in range(a,b-duration+1,step):
                        if any(t in absent or n*1440+t-offset in explicit_busy for t in range(minute,minute+duration)):
                            blocked+=1
                            continue
                        count+=1
                        offered+=1
                        expected_rows.append((key,hhmm(minute),hhmm(minute+duration), n*1440+minute-offset))
                status = 'available' if count else ('no_fit' if opens else 'closed')
                closed += status=='closed'
                expected_days.append((key,source,status,count,0))
            actual_rows = [(row['date'],row['startTime'],row['endTime'],
                            int((datetime.fromisoformat(row['start'])-origin).total_seconds()//60)) for row in result['slots']]
            actual_days = [(row['date'],row['rule'],row['status'],row['count'],row['skippedDst']) for row in result['days']]
            with self.subTest(case=index,name=name):
                self.assertEqual(actual_rows,expected_rows)
                self.assertEqual(actual_days,expected_days)
                self.assertFalse(result['truncated'])
                self.assertEqual(result['total'],len(expected_rows))
        self.assertGreater(min(offered,blocked),100)
        self.assertGreater(closed,10)


def utc_wall_images(day,name):
    """Independent inversion: enumerate UTC minutes and group by visible local wall time."""
    zone = ZoneInfo(name)
    center = datetime.combine(day,time(),timezone.utc)
    mapped = defaultdict(list)
    for i in range(-26*60,50*60+1):
        absolute = center+timedelta(minutes=i)
        local = absolute.astimezone(zone)
        if local.second!=0:
            continue
        m = (local.date()-day).days*1440+local.hour*60+local.minute
        if 0<=m<=1440:
            mapped[m].append(absolute)
    return mapped


class UTCMinuteInversionOracle(unittest.TestCase):
    def test_civil_transition_windows_independently_inverted_from_absolute_minutes(self):
        cases = [('Europe/Berlin','2026-03-29'),('Europe/Berlin','2026-10-25'),
                 ('Australia/Lord_Howe','2026-04-05'),('Australia/Lord_Howe','2026-10-04'),
                 ('Pacific/Apia','2011-12-30'),('Asia/Kathmandu','2026-12-21')]
        known = [(name,key) for name,key in cases if name in list_zones()]
        if not known:
            self.skipTest('No IANA zone data available')
        for name,key in known:
            day = date.fromisoformat(key)
            images = utc_wall_images(day,name)
            for a,b,duration,step in ((0,360,45,20),(60,240,30,30),(105,257,50,19),(120,365,110,22),(1080,1440,60,15)):
                config = workspace(name,exceptions=[{'date':key,**rules([(hhmm(a),hhmm(b))])}])
                result = suggest(config,query(key,duration,step))
                for ready in (a,b):
                    self.assertLessEqual(len(images[ready]),2)
                with self.subTest(name=name,key=key,window=(a,b,duration,step)):
                    if len(images[a])!=1 or len(images[b])!=1 or images[a][0]>=images[b][0]:
                        self.assertEqual(result['days'][0]['status'],'dst_unavailable')
                        self.assertEqual(result['slots'],[])
                        self.assertEqual(result['days'][0]['skippedDst'],0)
                    else:
                        expected,missing = [],0
                        for m in range(a,b-duration+1,step):
                            ends = images[m+duration]
                            if len(images[m])!=1 or len(ends)!=1 or ends[0]-images[m][0]!=timedelta(minutes=duration):
                                missing+=1
                                continue
                            expected.append((hhmm(m),hhmm(m+duration),images[m][0],ends[0]))
                        found = [(row['startTime'],row['endTime'],datetime.fromisoformat(row['start']),
                                  datetime.fromisoformat(row['end'])) for row in result['slots']]
                        self.assertEqual(found,expected)
                        self.assertEqual(result['days'][0]['skippedDst'],missing)
                        self.assertEqual(result['total'],len(expected))
