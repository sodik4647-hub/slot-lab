# Бумажная студия / Paper studio

Это вымышленные часы небольшой студии печати. Ни одна запись не относится к реальному клиенту. / These are made-up hours for a small print studio. No interval belongs to a real client.

Часовой пояс / Time zone: `Europe/Berlin`.

| День / Day | Открыто / Open | Перерыв / Break |
| --- | --- | --- |
| Понедельник / Monday | `09:00–14:00` | `11:00–12:00` |
| Вторник / Tuesday | `09:00–11:00` | — |
| Четверг / Thursday | `09:00–11:00` | — |
| Воскресенье / Sunday | `01:00–05:00` | — |

| Дата / Date | Исключение / Exception |
| --- | --- |
| `2026-10-27` | Закрыто / Closed |
| `2026-10-29` | Только / Only `15:00–16:00` |

Эти два соседних интервала заняты, даже если исходные события не связаны между собой. / The two adjacent intervals are busy even when the underlying events are unrelated.

| Начало / Start | Конец / End |
| --- | --- |
| `2026-10-26T09:00+01:00` | `2026-10-26T09:30+01:00` |
| `2026-10-26T09:30+01:00` | `2026-10-26T10:00+01:00` |

Ошибки при ручной проверке проще увидеть на дате `2026-10-26`: запрос на **30 минут** с шагом **30 минут** начинается в `10:00`, `10:30`, `12:00`, `12:30`, `13:00`, `13:30`. `09:30` ещё занято, а `10:00` уже свободно. Вторник закрыт, хотя обычно открыт. В четверг смена начинается в `15:00`, утренние часы исчезают. / The easiest date to check manually is `2026-10-26`: a **30-minute** request at **30-minute** intervals starts at `10:00`, `10:30`, `12:00`, `12:30`, `13:00`, `13:30`. `09:30` is still busy; `10:00` is free. Tuesday is closed despite its normal hours. Thursday opens at `15:00` instead of its normal morning hours.

Сравните также воскресенья `2026-03-29` и `2026-10-25`: местные часы переходят вперёд и назад соответственно. В демо занят интервал от `2026-10-25T02:30+02:00` до `2026-10-25T02:30+01:00`. На местных часах оба конца выглядят одинаково, но смещения разные: это один реальный час. / Compare Sunday `2026-03-29` with Sunday `2026-10-25`: the local clock jumps forward and back, respectively. The demo has a busy interval from `2026-10-25T02:30+02:00` to `2026-10-25T02:30+01:00`. The wall clock reads the same at both ends, but the explicit offsets make this one real hour.

Слоты только подготовлены для решения человеком; бронь никому не отправлена. / These options are for a human to review; no booking is sent.

Для короткого списка подберите окна с `2026-10-25` по `2026-10-27`, длительность и шаг 30 минут. Отметьте только `2026-10-25 01:00`, `2026-10-25 03:00` и `2026-10-26 13:30`. Первое окно показывает `+02:00`, второе и третье `+01:00`. Закрытый вторник и остальные варианты в текст не входят. / For a shortlist, calculate `2026-10-25` through `2026-10-27` with a 30-minute duration and step. Select only `2026-10-25 01:00`, `2026-10-25 03:00`, and `2026-10-26 13:30`. The first has offset `+02:00`; the other two have `+01:00`. The closed Tuesday and unselected times are not included.

Для проверки конкретного времени откройте `2026-10-26`: в `09:30` уже занято, а `10:45` с шагом 15 минут и длительностью 30 минут захватывает обед. Начало `10:10` помещается до обеда, но не попадает в шаг 30 минут. При шаге 5 минут оно доступно. / To check a specific time on `2026-10-26`, try `09:30` (busy), `10:45` with a 15-minute step and 30-minute duration (overlaps lunch), or `10:10` with a 30-minute step (off-grid). With a 5-minute step, `10:10` is available.

На отдельной копии откройте помощник местного времени и введите `2026-10-26 13:15–13:45`. Подставятся обе отметки со смещением `+01:00`. До сохранения подходящих окон всё ещё шесть; после сохранения остаются `10:00`, `10:30`, `12:00` и `12:30`. / On a separate copy, open the local-time helper and enter `2026-10-26 13:15–13:45`. Both filled timestamps have offset `+01:00`. Before saving there are still six suggestions; after saving, only `10:00`, `10:30`, `12:00`, and `12:30` remain.

В коротком списке из исходного демо выберите второй пояс `America/Los_Angeles`. Два берлинских времени 25 октября (`01:00 +02:00` и `03:00 +01:00`) будут показаны также как `16:00 −07:00` и `19:00 −07:00` **24 октября**. Это те же моменты времени, а не новые или перенесённые окна. / In the original demo shortlist, choose `America/Los_Angeles` as the second zone. The two Berlin starts on October 25 (`01:00 +02:00` and `03:00 +01:00`) are also shown as `16:00 −07:00` and `19:00 −07:00` on **October 24**. They are the same instants, not new or rescheduled slots.
