"""Offline Slot Lab wall rules, exact UTC selection, and scoped CSV offers."""

from __future__ import annotations

from bisect import bisect_right
import csv
from datetime import date, datetime, time, timedelta, timezone
from functools import lru_cache
import io
import re
import unicodedata
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

MIN_YEAR, MAX_YEAR = 2000, 2099
MAX_DAYS, MAX_SEGMENTS, MAX_EXCEPTIONS, MAX_BUSY, MAX_SLOTS = 14, 8, 366, 500, 1000
WEEKDAYS = tuple(str(i) for i in range(1,8))
UTC = timezone.utc
_DAY = re.compile(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', re.ASCII)
_WALL = re.compile(r'[0-9]{2}:[0-9]{2}', re.ASCII)
_BUSY = re.compile(r'([0-9]{4}-[0-9]{2}-[0-9]{2})T([0-9]{2}:[0-9]{2})(Z|[+-][0-9]{2}:[0-9]{2})', re.ASCII)
CSV_FIELDS = ('date','startTime','endTime','start','end','zone')


class SlotError(ValueError):
    """Controlled local input/scheduling error, without a side effect."""


@lru_cache(maxsize=1)
def _zone_names():
    try:
        names = available_timezones()
    except (OSError, ValueError):
        names = set()
    return tuple(sorted((names | {'UTC'}) - {'localtime','posixrules'}))


def list_zones():
    """Names offered by the actual local timezone provider, plus builtin UTC."""
    return list(_zone_names())


def _get_zone(name):
    if not isinstance(name,str) or len(name)>128 or name not in _zone_names():
        raise SlotError('Выберите часовой пояс из локального списка IANA.')
    if name == 'UTC':
        return UTC
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError,ValueError,OSError) as exc:
        raise SlotError('Данные этого часового пояса недоступны на устройстве.') from exc


def _calendar(value, *, bounded=True):
    if not isinstance(value,str) or _DAY.fullmatch(value) is None:
        raise SlotError('Укажите календарную дату ГГГГ-ММ-ДД.')
    try:
        result = date.fromisoformat(value)
    except ValueError as exc:
        raise SlotError('Такого календарного дня нет.') from exc
    if bounded and not MIN_YEAR <= result.year <= MAX_YEAR:
        raise SlotError(f'Поддерживаются даты с {MIN_YEAR} по {MAX_YEAR} год.')
    return result


def _clock(value, *, end=False):
    if end and value == '24:00':
        return 1440
    if not isinstance(value,str) or _WALL.fullmatch(value) is None:
        raise SlotError('Укажите время ЧЧ:ММ. 24:00 допускается только как конец.')
    h,m = map(int,value.split(':'))
    if h>23 or m>59:
        raise SlotError('Укажите время от 00:00 до 23:59; 24:00 только как конец.')
    return h*60+m


def _wall_text(minutes):
    return f'{minutes//60:02d}:{minutes%60:02d}'


def _exact_dict(item, fields, message):
    if not isinstance(item,dict) or set(item) != set(fields):
        raise SlotError(message)


def _segments(raw, label):
    if not isinstance(raw,list) or len(raw)>MAX_SEGMENTS:
        raise SlotError(f'{label}: не более {MAX_SEGMENTS} интервалов в день.')
    segments = []
    for item in raw:
        _exact_dict(item,('start','end'),f'{label}: нужны начало и конец интервала.')
        start,end = _clock(item['start']),_clock(item['end'],end=True)
        if start>=end:
            raise SlotError(f'{label}: конец должен быть позже начала в пределах дня.')
        segments.append((start,end))
    segments.sort()
    if any(previous[1]>following[0] for previous,following in zip(segments,segments[1:])):
        raise SlotError(f'{label}: интервалы не должны пересекаться.')
    return [{'start':_wall_text(start),'end':_wall_text(end)} for start,end in segments]


def _normalize_day(raw):
    _exact_dict(raw,('openings','breaks'),'Нужны рабочие интервалы и перерывы дня.')
    openings = _segments(raw['openings'],'Рабочее время')
    breaks = _segments(raw['breaks'],'Перерывы')
    if not openings and breaks:
        raise SlotError('В закрытый день перерывы не нужны.')
    return {'openings':openings,'breaks':breaks}


def _busy_utc(value):
    match = _BUSY.fullmatch(value) if isinstance(value,str) else None
    if match is None:
        raise SlotError('Занятость: нужны дата и время ЧЧ:ММ с Z или явным смещением ±ЧЧ:ММ.')
    day,wall,offset = match.groups()
    local = _calendar(day,bounded=False)
    minutes = _clock(wall)
    if offset == 'Z':
        zone = UTC
    else:
        hours,mins = map(int,offset[1:].split(':'))
        if hours>23 or mins>59:
            raise SlotError('Занятость: некорректное смещение от UTC.')
        zone = timezone(timedelta(minutes=(hours*60+mins)*(-1 if offset[0]=='-' else 1)))
    try:
        return datetime.combine(local,time(minutes//60,minutes%60),zone).astimezone(UTC)
    except (OverflowError,ValueError) as exc:
        raise SlotError('Занятость: время выходит за календарный диапазон.') from exc


def _utc_text(value):
    return value.isoformat(timespec='minutes').replace('+00:00','Z')


def normalize_config(raw):
    """Canonicalize the entire read/write workspace payload before any update."""
    _exact_dict(raw,('zone','weekly','exceptions','busy'),'Нужны часовой пояс, неделя, исключения и занятость.')
    zone = raw['zone']
    _get_zone(zone)
    _exact_dict(raw['weekly'],WEEKDAYS,'Неделя должна содержать все семь ISO-дней с 1 по 7.')
    weekly = {key:_normalize_day(raw['weekly'][key]) for key in WEEKDAYS}
    if not isinstance(raw['exceptions'],list) or len(raw['exceptions'])>MAX_EXCEPTIONS:
        raise SlotError(f'Допускается до {MAX_EXCEPTIONS} исключений по датам.')
    exceptions = {}
    for item in raw['exceptions']:
        _exact_dict(item,('date','openings','breaks'),'В исключении нужны дата, интервалы и перерывы.')
        when = _calendar(item['date']).isoformat()
        if when in exceptions:
            raise SlotError('Для даты может быть только одно исключение.')
        exceptions[when] = {'date':when,**_normalize_day({'openings':item['openings'],'breaks':item['breaks']})}
    if not isinstance(raw['busy'],list) or len(raw['busy'])>MAX_BUSY:
        raise SlotError(f'Допускается до {MAX_BUSY} интервалов занятости.')
    busy = set()
    for item in raw['busy']:
        _exact_dict(item,('start','end'),'Для занятости нужны два времени с явными смещениями.')
        start,end = _busy_utc(item['start']),_busy_utc(item['end'])
        if start>=end:
            raise SlotError('В UTC окончание занятости должно быть позже начала.')
        if (start,end) in busy:
            raise SlotError('Один и тот же интервал занятости повторяется.')
        busy.add((start,end))
    return {'zone':zone,'weekly':weekly,'exceptions':[exceptions[key] for key in sorted(exceptions)],
            'busy':[{'start':_utc_text(start),'end':_utc_text(end)} for start,end in sorted(busy)]}


def normalize_options(raw):
    required,optional = {'fromDate','durationMinutes'}, {'toDate','stepMinutes'}
    if not isinstance(raw,dict) or not required <= raw.keys() <= required | optional:
        raise SlotError('Укажите первую дату и длительность; конец диапазона и шаг необязательны.')
    start = _calendar(raw['fromDate'])
    end = _calendar(raw.get('toDate',raw['fromDate']))
    if not 0 <= (end-start).days < MAX_DAYS:
        raise SlotError(f'Укажите диапазон от 1 до {MAX_DAYS} дней в хронологическом порядке.')
    duration,step = raw['durationMinutes'],raw.get('stepMinutes',15)
    if type(duration) is not int or not 5 <= duration <= 480:
        raise SlotError('Длительность: целое число от 5 до 480 минут.')
    if type(step) is not int or not 5 <= step <= 120:
        raise SlotError('Шаг: целое число от 5 до 120 минут.')
    return {'fromDate':start.isoformat(),'toDate':end.isoformat(),'durationMinutes':duration,'stepMinutes':step}


def _wall_candidates(day, minutes, zone):
    """Return every distinct fold round-trip into UTC, sorted by actual time."""
    naive = datetime.combine(day,time())+timedelta(minutes=minutes)
    candidates = set()
    for fold in (0,1):
        probe = naive.replace(tzinfo=zone,fold=fold).astimezone(UTC)
        if probe.astimezone(zone).replace(tzinfo=None)==naive:
            candidates.add(probe)
    return sorted(candidates)


def _wall_resolution(day, minutes, zone):
    """Classify a wall minute without choosing an ambiguous fold."""
    candidates = _wall_candidates(day,minutes,zone)
    if not candidates:
        return 'nonexistent',None
    if len(candidates)>1:
        return 'ambiguous',None
    return 'unique',candidates[0]


def _merge(intervals):
    result = []
    for start,end in sorted(intervals):
        if result and start<=result[-1][1]:
            previous,bound = result[-1]
            result[-1] = previous,max(bound,end)
        else:
            result.append((start,end))
    return result


def _merged_busy(workspace):
    return _merge((_busy_utc(item['start']),_busy_utc(item['end'])) for item in workspace['busy'])


class _Blockers:
    def __init__(self, intervals):
        self.spans = intervals
        self.ends = [pair[1] for pair in intervals]

    def overlaps(self,start,end):
        index = bisect_right(self.ends,start)
        return index<len(self.spans) and self.spans[index][0]<end


_DST_SKIPPED = frozenset({'nonexistent_start','ambiguous_start','nonexistent_end','ambiguous_end','elapsed_mismatch'})


class _DayGrid:
    """One authoritative candidate evaluator used by the search and diagnosis."""
    def __init__(self,day,zone,rule,busy):
        self.day,self.zone,self.wall = day,zone,{}
        self.openings = [(_clock(item['start']),_clock(item['end'],end=True)) for item in rule['openings']]
        if not self.openings:
            self.initial='closed'
            return
        breaks = [(_clock(item['start']),_clock(item['end'],end=True)) for item in rule['breaks']]
        for a,b in self.openings+breaks:
            _,first = self.resolve(a)
            _,last = self.resolve(b)
            if first is None or last is None or first>=last:
                self.initial='dst_unavailable'
                return
        self.initial='no_fit'
        self.breaks = _Blockers(_merge((self.resolve(a)[1],self.resolve(b)[1]) for a,b in breaks))
        self.busy = _Blockers(busy)

    def resolve(self,minute):
        if minute not in self.wall:
            self.wall[minute]=_wall_resolution(self.day,minute,self.zone)
        return self.wall[minute]

    def evaluate(self,minute,duration,step):
        if self.initial!='no_fit':
            return self.initial,None
        span = next(((a,b) for a,b in self.openings if a<=minute<b),None)
        if span is None:
            return 'outside_opening',None
        a,b = span
        finish = minute+duration
        if finish>b:
            return 'ends_after_opening',None
        resolution,start = self.resolve(minute)
        if resolution!='unique':
            return f'{resolution}_start',None
        resolution,end = self.resolve(finish)
        if resolution!='unique':
            return f'{resolution}_end',None
        if end-start!=timedelta(minutes=duration) or start<self.resolve(a)[1] or end>self.resolve(b)[1]:
            return 'elapsed_mismatch',None
        if (minute-a)%step:
            return 'off_grid',None
        if self.breaks.overlaps(start,end):
            return 'break',None
        if self.busy.overlaps(start,end):
            return 'busy',None
        return 'available',{
            'date':self.day.isoformat(),'startTime':_wall_text(minute),'endTime':_wall_text(finish),
            'start':start.astimezone(self.zone).isoformat(timespec='minutes'),
            'end':end.astimezone(self.zone).isoformat(timespec='minutes'),
        }


def _date_rule(workspace,day):
    key=day.isoformat()
    for exception in workspace['exceptions']:
        if exception['date']==key:
            return 'exception',exception
    return 'weekly',workspace['weekly'][str(day.isoweekday())]


def suggest(config, options):
    """Suggest, never book: deterministic chronological, bounded, and exact."""
    workspace = normalize_config(config)
    query = normalize_options(options)
    zone = _get_zone(workspace['zone'])
    start,end = date.fromisoformat(query['fromDate']),date.fromisoformat(query['toDate'])
    duration,step = query['durationMinutes'],query['stepMinutes']
    busy = _merged_busy(workspace)
    days,slots,total = [],[],0
    for n in range((end-start).days+1):
        day = start+timedelta(days=n)
        source,rule = _date_rule(workspace,day)
        grid = _DayGrid(day,zone,rule,busy)
        row = {'date':day.isoformat(),'rule':source,'status':grid.initial,'count':0,'skippedDst':0}
        days.append(row)
        if grid.initial!='no_fit':
            continue
        for a,b in grid.openings:
            for minute in range(a,b-duration+1,step):
                verdict,slot = grid.evaluate(minute,duration,step)
                if verdict in _DST_SKIPPED:
                    row['skippedDst']+=1
                if slot is not None:
                    row['count']+=1
                    row['status']='available'
                    total+=1
                    if len(slots)<MAX_SLOTS:
                        slots.append(slot)
    return {'zone':workspace['zone'],**query,'total':total,'truncated':total>len(slots),'slots':slots,'days':days}


def _csv_literal(value):
    if not isinstance(value,str):
        return value
    head = next((char for char in value if not char.isspace() and unicodedata.category(char)!='Cf'),'')
    return "'"+value if head and head in '=+-@−' else value


def export_csv(result):
    """Write generated offers only, with bounded query scope and explicit offsets."""
    out = io.StringIO(newline='')
    writer = csv.writer(out,lineterminator='\r\n')
    writer.writerow(CSV_FIELDS)
    for slot in result['slots']:
        writer.writerow(_csv_literal((slot if key in slot else result)[key]) for key in CSV_FIELDS)
    return '\ufeff'+out.getvalue()
