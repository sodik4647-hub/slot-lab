"""Read-only proposals verified against the exact bounded Slot Lab view."""

from __future__ import annotations

from slot_data import SlotError, _busy_utc, suggest

MIN_SELECTED, MAX_SELECTED = 2, 5


def _pair(row):
    start,end = _busy_utc(row['start']),_busy_utc(row['end'])
    if start>=end:
        raise SlotError('В выбранном окне конец должен быть после начала.')
    return start,end


def _selected_pairs(raw):
    if not isinstance(raw,list) or not MIN_SELECTED <= len(raw) <= MAX_SELECTED:
        raise SlotError(f'Отметьте от {MIN_SELECTED} до {MAX_SELECTED} предложенных окон.')
    chosen = set()
    for row in raw:
        if not isinstance(row,dict) or set(row)!={'start','end'}:
            raise SlotError('Выбор должен содержать только начало и конец каждого окна.')
        pair = _pair(row)
        if pair in chosen:
            raise SlotError('Одно окно в списке повторяется.')
        chosen.add(pair)
    return chosen


def build_shortlist(config,options,selected):
    """Only slots that would display in this exact bounded suggestion view.

    Callers check current revision separately. Equivalent explicit offsets for
    the same absolute pair are the same selection; text always uses the view's
    timezone-aware output, never user-supplied strings or stored busy details.
    """
    chosen = _selected_pairs(selected)
    result = suggest(config,options)
    rows = [slot for slot in result['slots'] if _pair(slot) in chosen]
    if len(rows)!=len(chosen):
        raise SlotError('Одно из выбранных окон отсутствует в текущем показанном списке.')
    header = f"Предлагаемое время: {result['zone']}. Длительность: {result['durationMinutes']} мин."
    lines = [header, *(f"{slot['start']} → {slot['end']}" for slot in rows),
             'Выбор времени не является бронированием.']
    output = {key:result[key] for key in ('zone','fromDate','toDate','durationMinutes','stepMinutes')}
    return {**output,'count':len(rows),'slots':rows,'text':'\n'.join(lines)+'\n'}
