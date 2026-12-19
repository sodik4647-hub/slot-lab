"""Read-only IANA conversion of already revalidated shortlist instants."""

from __future__ import annotations

from slot_data import SlotError, _busy_utc, _get_zone


def compare_shortlist(shortlist,comparison_zone):
    """Return an additive local comparison without changing the source offers.

    This is an instant conversion, never a new wall-time resolution: if the
    destination hour repeats, the exact offset follows each original instant.
    No destination availability or reservations are inferred.
    """
    source=shortlist['zone']
    _get_zone(source)
    destination=_get_zone(comparison_zone)
    if comparison_zone==source:
        raise SlotError('Выберите другой часовой пояс для сравнения.')
    header=f"Предлагаемое время: {source} и {comparison_zone}. Длительность: {shortlist['durationMinutes']} мин."
    lines,rows=[header],[]
    for number,slot in enumerate(shortlist['slots'],1):
        source_start,source_end=slot['start'],slot['end']
        start=_busy_utc(source_start).astimezone(destination).isoformat(timespec='minutes')
        end=_busy_utc(source_end).astimezone(destination).isoformat(timespec='minutes')
        rows.append({'sourceStart':source_start,'sourceEnd':source_end,'start':start,'end':end})
        lines.extend((f'{number}. {source}: {source_start} → {source_end}',
                      f'   {comparison_zone}: {start} → {end}'))
    lines.append('Выбор времени не является бронированием.')
    return {**shortlist,'text':'\n'.join(lines)+'\n','comparison':{'zone':comparison_zone,'slots':rows}}
