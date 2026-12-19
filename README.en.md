# Slot Lab

[Русский](README.md) · English

An offline appointment-time planner for a small studio or an independent professional. Set opening hours, mark any existing busy intervals, and see times you can offer. Slot Lab does not book appointments, send messages, connect to calendars, or check a customer's availability.

## Run locally

You need Python 3.9 or newer and an available IANA time-zone database. From the extracted folder on Linux or macOS:

```sh
sh ./run.sh
```

Open the printed `http://127.0.0.1:…` address in a browser on the same computer. Stop the app with Ctrl+C. Do not expose the port to the internet. With Python and the time-zone database already available, the app needs no account, internet connection, or extra Python packages. Linux stores workspace data in `~/.local/share/slot-lab/`, or in `slot-lab` under your configured `$XDG_DATA_HOME`. The macOS default directory is `~/Library/Application Support/Slot Lab/`.

If the app cannot find your time zone, check the exact name and the availability of the time-zone database. For example:

```sh
python3 -c 'from zoneinfo import ZoneInfo; print(ZoneInfo("Europe/Berlin").key)'
```

UTC remains available without the regional database, but the demo below needs `Europe/Berlin`.

## Opening hours and exceptions

Choose a time zone and define a normal week. Set opening hours such as `09:00–14:00`, with a separate lunch break from `11:00` to `12:00`. An exception replaces the day's entire weekly schedule: close the day or specify only the hours you want to open.

If a busy interval ends at `10:00`, a proposed slot may start at exactly `10:00` if it fits the rest of the schedule.

Suggestions use your saved rules only. Leave the end date blank for one day, or specify an inclusive range of up to 14 calendar days. Meeting duration is 5–480 minutes. Start times are spaced by 5–120 minutes (default 15), on a grid anchored at each opening's start. Choose a smaller step if a free start falls between grid points.

Around a clock change, Slot Lab excludes a proposed slot if either wall time is ambiguous or missing, or if actual elapsed time differs from the requested duration. If a working-hour or break boundary is ambiguous or missing, the whole date is excluded so a restriction cannot disappear by accident. To work around this on a particular date, set an exception with unambiguous endpoints and recalculate.

## Mark time as already busy

1. Click **Добавить занятость** (Add busy time) and open **Указать местные начало и конец** (Enter local start and end). Fill both dates and times in the saved schedule zone. For midnight, use `00:00` on the actual calendar date.
2. Click **Проверить местное время** (Check local time). Select an offset for each endpoint, then click **Подставить начало и конец** (Fill start and end). This only fills the two fields below.
3. Verify both fields and click **Сохранить интервал** (Save interval). Only this step changes availability. The app does not create an appointment or send anything to a calendar.

When a clock hour repeats, select an occurrence for each endpoint. In `Europe/Berlin`, `2026-10-25 02:15` at `+02:00` is one hour before the same clock reading at `+01:00`. Reversing the offsets does not make a valid interval. The spring `2026-03-29 02:15` does not exist in this zone, so there is nothing to fill. Recheck local inputs after a zone change. If you already know the exact timestamps, enter them directly with numeric offsets, for example `2026-10-26T09:00+01:00` (no seconds). The saved busy list shows UTC.

## Try a fictional studio

[Paper studio example](examples/paper-studio.md): lunch break, closed Tuesday, shortened Thursday, and adjacent busy intervals. Open a separate copy of the [included demo](examples/paper-studio-demo-backup.json):

```sh
mkdir -p "$HOME/Slot Lab Examples"
python3 -B server.py inspect-backup examples/paper-studio-demo-backup.json
python3 -B server.py restore-backup examples/paper-studio-demo-backup.json --db "$HOME/Slot Lab Examples/Studio demo.json"
python3 -B server.py --db "$HOME/Slot Lab Examples/Studio demo.json" --port 0
```

If `Studio demo.json` already exists, choose another name and use it in both of the last two commands. The interface is in Russian. Under **Предложения окон** (Suggestions), set **С даты** (From) to `2026-10-26`, leave **По дату** (Through) blank, set **Длительность, мин.** (Duration) and **Шаг начала, мин.** (Step) to **30**, then click **Рассчитать окна** (Calculate). Date pickers follow your browser locale. The six starts are `10:00`, `10:30`, `12:00`, `12:30`, `13:00`, `13:30`. `09:30` is still busy. On `2026-10-27`, the result is empty. Suggestions are not bookings.

Check the date and time zone before offering a time to someone. If another tab changes availability, a stale CSV will not download. Your search inputs stay in the form so you can calculate again.

| In English | Control in the interface |
| --- | --- |
| Set time zone and regular hours | Рабочая неделя → Часовой пояс → Сохранить правила |
| Add a date exception | Добавить исключение → Сохранить исключение |
| Enter an existing busy interval | Добавить занятость → Указать местные начало и конец → Сохранить интервал |
| Calculate and download proposed times | Рассчитать окна → Скачать предложения (CSV) |
| Download a workspace backup | Скачать копию JSON |

## Prepare a short list to share yourself

In **Короткий список** (Shortlist), tick **В список** (Add to shortlist) beside two to five suggestions, using different result pages if needed. Click **Подготовить текст** (Prepare text), then **Скопировать текст** (Copy text) or **Скачать текст (.txt)** (Download text). Only the selected times are included, in chronological order, with dates, the time-zone name, and UTC offsets. For an example, use `2026-10-25` through `2026-10-27` with 30-minute duration and step. On 25 October the `01:00` and `03:00` suggestions have different offsets; the text keeps both.

This does not send anything or book a meeting. If you change dates or availability, calculate again and make a new selection. If your browser refuses clipboard access, prepare the text again and select it manually, or download the TXT. Confirm appointments separately.

To show the same times to someone in another zone, choose **Второй часовой пояс (необязательно)** (Optional second time zone), then click **Подготовить текст** again. Your search still uses the working zone. The shortlist shows each instant in both zones, and the calendar date may differ: in the demo, `25 October 01:00` in `Europe/Berlin` is `24 October 16:00` in `America/Los_Angeles`. Select **Без второго пояса** (No second zone) to return to the original format. This choice does not change the working zone and is not saved in the workspace.

## Check a requested start time

Open **Проверка времени** (Time check). Set **Дата проверки** (Date), **Местное начало** (Local start), **Длительность, мин.** (Duration), and **Шаг начала, мин.** (Start-time step), then click **Проверить время** (Check time). Enter the time in the workspace's saved zone. The check explains why a time does not fit, for example an existing busy interval, a break, opening hours, or a start that is off the selected grid. It may show up to three nearby times on the same day using the same duration and step. It does not pick or add them to your shortlist.

In the demo on `2026-10-26`, a requested `10:10` start with a 30-minute duration and a 30-minute step is off the grid anchored at the `09:00` opening. Change the step to 5 minutes and check again: `10:10–10:40` is available in `Europe/Berlin` (`+01:00`). If another tab changes the schedule, recheck with the current rules before offering the time.

## Files and privacy

- **CSV** (Download suggestions) contains the current calculated range, not just the page on screen: up to the first 1,000 slots in order. It does not expose the saved busy intervals or restore your workspace. Share only the times you intend to reveal.
- **JSON** (Download JSON copy) stores settings, exceptions, and busy intervals. It is not encrypted. Keep it private and do not commit a working copy to Git. To open a downloaded backup, reuse the commands above with that JSON and a new destination name in an existing folder. Restore neither merges workspaces nor replaces the active file.

## Verification

```sh
python3 -B -m unittest discover -s tests -p 'test_*.py' -v
python3 -B scripts/operator_slotlab_check.py
python3 -B scripts/operator_slotlab_shortlist_check.py
python3 -B scripts/operator_slotlab_diagnose_check.py
python3 -B scripts/operator_slotlab_busy_local_check.py
python3 -B scripts/operator_slotlab_shortlist_zones_check.py
```

The fictional workflow was verified on Linux with Python 3.12 and real Chromium, including the Russian controls with an English browser locale, clock changes, stale export, and isolated recovery. Checks use `Europe/Berlin`, `Australia/Lord_Howe`, and `America/Los_Angeles`. Native macOS and Windows runtime were not checked.
