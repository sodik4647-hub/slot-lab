# Slot Lab — local contract

Offline availability planning, one synthetic/workspace file. No account, external calendar, booking, messages, customer names or API fetch. Installation and browsers are local. Python stdlib with its IANA timezone data when present, UTC fallback.

Run `python3 server.py --db FILE --port 0` (alias `--data`). Stdout first line `Slot Lab: http://127.0.0.1:<port>`. Only localhost. `run.sh` uses separate default workspace data and prepares its parent; explicit paths require a preexisting parent. Use the same computer's browser. Fixed static routes `/`, `/assets/style.css`, `/assets/app.js`, `/assets/mark.svg`, plain-text `/README.md`.

## Exact persisted workspace

```text
{
 schema:1, revision,
 zone: IANA-name,
 weekly: {'1':{openings,breaks}, ...,'7':{openings,breaks}},
 exceptions:[{date,openings,breaks}],
 busy:[{start,end}]
}
```

- Weekly keys are all seven ISO weekdays: Monday `"1"` through Sunday `"7"`. `openings` and `breaks` are each arrays of at most eight intervals `{start,end}` with zero-padded local HH:MM; `24:00` only as end. Each interval is positive and half-open, wholly within the named day. Touching intervals of the same type allowed, overlap within a type refused. Breaks overlap/subtract opening segments as appropriate. Suggestions fit entirely inside one opening segment. The step is anchored to that segment's local start.
- Exception date is a strict local ISO day (years 2000–2099); at most 366 distinct exceptions. An exception fully replaces that day's weekly openings and breaks. Empty openings means closed; no intervals in a closed exception.
- Busy list: at most 500 intervals `{start,end}`. Input is explicit offset-aware ISO minutes `YYYY-MM-DDTHH:MMZ` or `YYYY-MM-DDTHH:MM±HH:MM`, with no seconds or naive local values. End strictly after start in actual UTC. Saved timestamps use UTC minute `Z`. Adjacent and overlapping blockers are allowed and act as one occupied span; no event label or source metadata.
- Named zone is verified against actual local providers; UTC remains available without configured IANA files. Changing zone changes interpretation of weekly and exception wall times but keeps the explicit busy instants absolute.
- Entire workspace saves in one compare-and-set. Reordering equivalent intervals or saving identical normalized state does not increment a revision. No partial edits or external actions. Startup validates the same v1 structure as backup restore.

## Suggestions

`POST /api/suggest` receives required `{revision,fromDate,durationMinutes}` plus optional `{toDate,stepMinutes,format}`. Date is user-selected local calendar day years 2000–2099. Missing `toDate` means same date; range inclusive at most 14 days. Duration is an integer 5..480 minutes. Step is an integer 5..120, default 15. Exact start/end-touch with busy/break intervals allowed (half-open).

Convert local opening and break boundaries to UTC only if they map uniquely. If any boundary on an otherwise open day has no local instant or occurs twice (spring gap/autumn repetition), do not suggest any times on that date. Otherwise, exclude each candidate with a nonexistent/ambiguous local endpoint or elapsed UTC duration different from the chosen minutes, even if its wall length looks correct. User-entered busy timestamps have explicit offsets so they are not ambiguous. Compare blockers in actual UTC. Display suggested local timestamps with their numeric offset (not inferred in the client).

```text
{revision,suggestions:{
  zone,fromDate,toDate,durationMinutes,stepMinutes,total,truncated,
  slots:[{date,startTime,endTime,start,end}],
  days:[{date,rule,status,count,skippedDst}]
}}
```

Chronological slots include local wall HH:MM (`endTime` may be 24:00 on the chosen date) and aware local `start`/`end` ISO minutes with offset. `total` is all matching slots, but only first 1000 are returned and `truncated` indicates that cap. `rule` is weekly or exception. Day `status` is available, closed, no_fit, or dst_unavailable. `count` is actual eligible slots before global cap; `skippedDst` counts excluded candidate windows (0 when the entire day boundary is unresolved and candidates were not evaluated). No source/busy event data appears in export.

`format` defaults to json; `format:"csv"` explicitly downloads `slot-lab-suggestions.csv`, UTF-8 BOM, using exactly the requested revision/date/duration/step and same bounded visible first 1000 rows. The caller should explain truncation and require a current preview before offering download. No suggestion reserves time or writes anything.

## Transport and recovery

| Method | Path | Input | Success |
| --- | --- | --- | --- |
| GET | /api/state | none | exact persisted v1 state |
| GET | /api/zones | none | `{zones:[IANA names...]}` sorted |
| PUT | /api/workspace | `{revision,zone,weekly,exceptions,busy}` | normalized saved state |
| POST | /api/suggest | scope above | JSON result or named CSV |
| GET | /api/backup | none | `slot-lab-workspace.json` exact canonical state |

Errors JSON `{error,message}`: invalid parameters 400 `invalid`; stale revision 409 `stale`; unsupported method 405; storage failure 503; oversized request 413 and invalid MIME 415. Both suggestions and CSV check exact current revision. On cold start no payload file for empty state until explicit configuration save.

`python3 server.py inspect-backup FILE` validates exact schema with current local timezone provider and returns `{schema,revision,zone,openingCount,breakCount,exceptionCount,busyCount}`; segment counts include weekly and exception records. `python3 server.py restore-backup FILE --db NEWFILE` uses only a separate previously nonexistent path. Existing target/source files are never replaced; no merge or delete. A downloaded canonical backup round-trips exact bytes. Copy may have a separate lock file, not source content. Do not store personal/customer data.

## Quote an explicit shortlist (V2)

`POST /api/shortlist` receives `{revision,fromDate,durationMinutes,selected:[{start,end}]}` with optional `{toDate,stepMinutes,format}`. Date and duration/step rules are exactly those of `/api/suggest` (defaults apply identically). There must be **2–5** distinct selected start/end pairs. Values are strict ISO minute timestamps with explicit UTC offset or Z. Equivalence is by both absolute UTC instants; alternate offset spelling for the same pair does not make a new time.

The server checks the current revision, recalculates the entire specified suggestion scope and matches selections only to the same **first 1000** visible authoritative slots. It rejects a hidden, obsolete, nonmatching, duplicate or wrong-duration pair, not just its start. Pair order in the request does not affect output: final rows are chronological and use the exact server-generated wall time and numeric local offset. Selection does not create appointments or reserves; there is no persistence.

Default response:

```text
{revision,shortlist:{
 zone,fromDate,toDate,durationMinutes,stepMinutes,count,
 slots:[{date,startTime,endTime,start,end}],
 text
}}
```

Optional `format:"text"` explicitly downloads `slot-lab-shortlist.txt` as `text/plain; charset=utf-8`, with exactly the same bytes as the JSON `text` (UTF-8, LF, final newline). Header `Предлагаемое время: ZONE. Длительность: N мин.`; each line has the actual local ISO start and end with offsets separated by an arrow; dates are explicit even across midnight. Final line `Выбор времени не является бронированием.` No original busy intervals, explanations, contacts, note or source metadata. A stale revision yields 409 and no attachment, invalid cardinality/scope/pair/format 400 and no attachment. Revisions and v1 backup schema unchanged.

## Explain a requested start (V3)

`POST /api/diagnose` receives required `{revision,date,startTime,durationMinutes}` plus optional `{stepMinutes}`. The user chooses this exact local date and HH:MM start (not 24:00), duration and step; date year bounds and duration/step constraints/defaults are exactly those of suggestions. Scope is this one date, not tomorrow or another opening chosen on the user's behalf. The same transition and blocker logic validates whether this start belongs to the available suggestion grid.

```text
{revision,diagnosis:{
 zone,date,startTime,endTime,durationMinutes,stepMinutes,
 rule,status,slot,nearest
}}
```

`endTime` is the nominal wall end (HH:MM or 24:00); null if beyond that day's end. `rule` is weekly or exception. One reason is selected in fixed order, from first applicable:

1. `closed`: resolved day has no opening intervals.
2. `dst_unavailable`: some opening or break boundary in that day isn't uniquely valid.
3. `outside_opening`: the requested start isn't in any half-open opening.
4. `ends_after_opening`: the nominal end extends past its own opening segment.
5. `nonexistent_start` or `ambiguous_start`: local start maps to none or multiple instants.
6. `nonexistent_end` or `ambiguous_end`: local end maps to none or multiple instants.
7. `elapsed_mismatch`: elapsed UTC duration doesn't match the requested minutes.
8. `off_grid`: requested start doesn't sit on the chosen step anchored at that opening's start.
9. `break`: overlap with a scheduled break.
10. `busy`: overlap with existing busy time.
11. `available`: exact matching offered slot.

`slot` is an ordinary V1 suggestion row (local offset-bearing exact times) only when available, otherwise null. `nearest` is empty when available; when unavailable, contains at most three already available V1 windows in this same date/duration/step scope, ordered by smallest distance in local start minutes then earlier time. No raw busy identities/intervals, reservation, exported file, calendar traffic, input changes or storage changes. Unknown/malformed fields or options 400; stale revision 409 and no diagnosis. Backup schema and V1/V2 outputs unchanged.

## Resolve local wall times for the Busy editor (V4)

`POST /api/busy/resolve` accepts exact `{revision,startDate,startTime,endDate,endTime}`. Each date is an actual local calendar day in 2000–2099, each time strict wall HH:MM; for midnight enter 00:00 on its actual calendar date (not 24:00). The server uses the saved workspace IANA zone at the supplied revision, not the browser, system-default zone, or any zone attached to this request.

```text
{revision,resolution:{
 zone,
 start:{date,time,status,choices:[{local,utc,offset}]},
 end:{date,time,status,choices:[{local,utc,offset}]}
}}
```

Evaluate endpoints independently. A spring gap or skipped civil date gives `nonexistent` with zero choices, a unique wall minute gives `unique` with one, and a repeated wall minute gives `ambiguous` with two choices sorted earliest absolute UTC first. `local` is the actual ISO minute with numeric IANA offset (for the existing Busy fields), `utc` the canonical ISO minute Z, and `offset` the visible signed HH:MM. No suggestion or assumption about which repeated occurrence the operator meant. In an overlap, equal local start/end wall strings can form a positive interval if the operator chooses earlier then later occurrence. The helper doesn't reject nominal wall-date order; actual end must be strictly after actual start for a positive interval.

The result is a draft aid, not a calendar entry; it does not place or write anything even for a uniquely valid time pair. The browser may input selected normalized timestamps into the existing edit form only on an explicit action; actual scheduling config writes only on the usual explicit `PUT /api/workspace`, which validates the chosen normalized interval in UTC. Changing local inputs, revision or configured zone invalidates the resolved selection. Malformed input 400, stale revision 409; no export/attachment and no busy-source metadata. Prior backup schema/routes unchanged.

## Optional second timezone for an explicit shortlist (V5)

The existing read-only `POST /api/shortlist` accepts an optional `comparisonZone` in addition to the V2 fields. Omit it for an identical V2 response and text byte for byte. If supplied, it must be an exact distinct string from the current `GET /api/zones` list with timezone data readable on this device. No whitespace normalization, arbitrary offset, `null` or empty string. A second spelling from the real IANA list is allowed even if it happens to have the same offset; the saved workspace zone name itself is refused. This selection neither modifies the workspace zone nor influences availability, the scope dates, or whether the exact 2–5 requested pairs appear in the visible primary shortlist. A stale revision yields the usual 409, no metadata or output file; invalid values on the current revision yield 400.

When a comparison zone is supplied, the unchanged primary `shortlist.slots` is joined by:

```text
shortlist.comparison={zone,slots:[{sourceStart,sourceEnd,start,end}]}
```

Rows follow the validated primary shortlist order. `sourceStart` and `sourceEnd` exactly equal the corresponding primary slot ISO strings. `start` and `end` are the same two UTC instants projected into the named destination timezone, with explicit dates and independently calculated numeric offsets. During a repeated hour the second wall clock can appear earlier even though the UTC interval is positive. Both calendar dates are present for midnight/year changes; the displayed destination date can fall outside the selectable source query range. No busy/calendar data or contact is exposed.

With a comparison zone, `shortlist.text` and explicit `format:"text"` (same `slot-lab-shortlist.txt` filename) follow this exact shape with UTF-8 LF including a final LF:

```text
Предлагаемое время: SOURCE и DESTINATION. Длительность: N мин.
1. SOURCE: SOURCE_START → SOURCE_END
   DESTINATION: DEST_START → DEST_END
2. SOURCE: SOURCE_START → SOURCE_END
   DESTINATION: DEST_START → DEST_END
Выбор времени не является бронированием.
```

The comparison is only a way to show the same times to an operator in two timezones. It does not create appointments, contacts, files on the server, or workspace writes. No change to snapshot format, and the same concrete data and exact output remain available after restart.
