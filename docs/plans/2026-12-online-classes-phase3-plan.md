# Plan: online classes and announcements, Phase 3 of 3

Status: **approved 2026-12-23**, D1–D14 as recommended, including every **[policy]** item (retention 30 days; the row is
cleared and kept, D9), with two clarifications, now in D3 and D7. Part A only for now: Phase 2 is deployed before Part A is
merged, and Part B waits for that merge. Written 2026-12-23 against `main` at `f35503a`. Two parts, each on its own branch,
reviewed and merged separately:

- **Part A:** archive (recordings and «کارنامه») and retention of personal access data. `feature/online-phase3-a`.
- **Part B:** the student calendar and two director filters. `feature/online-phase3-b`, only after Part A is merged.

Builds on ADR-027 to ADR-029. No notifications, no scheduler, no platform API. "D3" below means this plan's D3;
earlier decisions are written "Phase 2 D3".

## 0. Baseline and findings

**Baseline:** full suite on PostgreSQL at `203f0c9`: 1585 OK. `main` has the same code, so I won't run it again.

1. **Existing bug: a postponed event counts as ended.** `clear_access_rows` and `series.has_ended` look only at the
   stored end time. A postponed exam keeps its old time until the new one is entered, so the admin action «حذف
   دسترسی‌های شخصی» deletes its rows although the exam is still to come. I confirmed this with a throwaway test. An
   automatic cleanup would make it much worse, so it is fixed first (D7).
2. **The audience rule has no year.** An event of last year for «پایه‌ی پنجم» also matches this year's fifth graders.
   Today the 14-day tab hides this. An archive, and above all a recording's own URL, must limit the year themselves (D5).
3. **`OnlineEvent` has no academic year.** The archive goes by date, from the start of the student's current year.
4. **`duplicate_event` copies every column of an event.** A results link stored on the event would be copied to the new
   one. This is one reason links get their own table (D1).
5. **The panels show series occurrences only in «گزارش کلاس‌های من»**, whose «گذشته» tab covers 14 days (D3).
6. **An abandoned Excel preview stays in the session table.** It is encrypted and the page refuses it after 30 minutes,
   but the row stays until sessions are cleaned. The command's documentation will add Django's `clearsessions`.
7. **Deploy order.** Phase 2 isn't deployed, and its checklist pulls `main` and stops if it sees a migration other than
   0003–0008. Once Part A is merged, `main` also has 0009 and 0010. **Deploy Phase 2 before merging Part A**, or I update
   the checklist to cover both.

## 1. Decisions

The four **[policy]** items are the school's to decide.

### Archive

**D1. One new table, `OnlineEventLink`, not columns on the event.**
Fields: `event`, `kind` (ضبط / کارنامه), `title`, `url`, `available_until` (Jalali date, recordings only), who and when.
At most one «کارنامه» per event, by a database constraint.
- The series sync, the detach rule, «کپی» and the change log only handle the event's own fields, so none of them can touch
  a link or be triggered by one. Tests will hold this.
- Links can be added only to an event that is «طبق برنامه» and has ended. If the event is later cancelled, postponed or
  moved to the future, its links are hidden, not deleted.
- A link can be deleted (after a confirmation). It is the school's own entry, not a record of what a student did.

**D2. The link rules: https, no `user@`, any domain.** The existing `validate_https_url`, without the platform's domain
list: recordings are often on Aparat or a file server, not on the class platform. The «کارنامه» form carries this warning:
«این لینک برای همه‌ی مخاطبان یکی است. فایلی که نمره‌ی دانش‌آموزان دیگر در آن است نگذارید.»

**D3. [policy] Who may add recordings and results.** Recommended:

| Who | May |
|---|---|
| Whoever may edit the event (admin in their branches; a teacher or supporter for their own event) | Add, change and delete all its links |
| A teacher who doesn't own it | Add links, and change or delete **their own**, only if the event has a subject and **every class it reaches** is one where they teach that subject |
| Anyone else, including a supporter on an event they didn't make | See nothing new; 404 |

- This covers the normal weekly class, which an admin makes for one class and one subject. In a class shared by 5A and 5B,
  5A's teacher can't change anything 5B sees; only an admin adds that recording. It is one session with one recording, so
  one person adding it is enough.
- "Every class it reaches" is checked from the current students on each request, through `audience.py`.
- Rejected: links limited to some classes of the event. That is a second audience inside the first, and two teachers could
  post different recordings of the same session.
- When a teacher can't add a link to an event in their report, because it has no subject or reaches other classes, the page
  says so in one short sentence and tells them to ask the school (clarification 2). It doesn't just leave the button out.
- Limit: a teacher finds a weekly session through the reports' «گذشته» tab, so for 14 days. After that an admin adds it.
- No new permission to grant: in the admin, links follow the right to change the event.

**D4. What a student who changed class sees.** Recommended: **the one audience rule, with the current class.** A student who
moves from 5A to 5B sees 5B's archive for the whole year and no longer 5A's. That is what they need in order to catch up,
and it is the rule on every other page. Events that list the student by name follow them. Remembering past classes would
need a second audience rule.

**D5. The archive's range.** From the start of the student's current academic year until now, or the last
`ONLINE_PAST_DAYS` if that is longer. One function decides, and both the page and the links' URLs use it. When the next
year becomes current, the old archive closes. A student with no current enrolment sees nothing.

**D6. [policy] Counting who opened a recording.** Recommended: **not now.** Nobody has asked for the report, and for
children, data we don't need is better not collected. Recordings open through our own URL, so counting can be added later in
its own table without changing any link. It would never be mixed with live class opens.

### Retention

**D7. What "ended" means.** An active postponed event has not ended, whatever its stored time, and neither has a series that
has one. The fix covers the two existing admin delete actions too. The command lists the postponed events it skipped, so
a forgotten one doesn't keep passwords for ever.
Retention also covers cancelled and inactive events once their time has passed: only an **active postponed** event counts
as not ended (clarification 1).

**D8. [policy] How long personal access data is kept.** Recommended: **30 days** after the end, as
`ONLINE_ACCESS_RETENTION_DAYS`. That leaves time to settle a complaint about an exam and is longer than the 14-day «گذشته»
tab. For a series, the 30 days start when its last date and last occurrence are over (`has_ended`, asked about 30 days ago).

**D9. Clear the row, don't delete it.** A new nullable `cleared_at`. The constraint `online_access_has_a_way_in` becomes:
either `cleared_at` is empty and the row has a way in, or `cleared_at` is set and **everything** in the row is blank.
- **Why keep the row:** the school can still answer "did my child have a password for that exam?" with «داشت؛ در این تاریخ
  پاک شد». Also, deleting an occurrence's own row would make its report show the series' row instead.
- **The cost:** every reader must know about cleared rows. For the student's card, «لینک شما هنوز ثبت نشده», the change log
  and the import, a cleared row counts as **no row**. In the reports of an ended event it counts as a row and shows «پاک شده».
- Entering new data in a cleared row makes it an ordinary row again.
- **The alternative** is deleting the rows, as the admin action does: no migration and far fewer changes, but no evidence.
  If the school doesn't need that answer, choose it.

**D10. [policy] What is cleared.** Recommended: the link, password and code, **and also the username and the note**. A
username often identifies the child, and staff sometimes write a password in the note. The student, the owner, who last
edited the row and when all stay. An event's shared link isn't personal data and isn't touched.

### Calendar (Part B)

**D11. What a day shows.** Titles, times and status only, never a link, a username or a button.
- An event leads to its card on the student page, or in the archive once it is older than the «گذشته» tab.
- A cancelled event stays, marked «لغو شد». A postponed one has no date, so it is listed under the calendar.
- «جدید» and «تغییر کرد» are shown, but only the student page clears them.

**D12. Closures.** From `academic_calendar.services.Closures`, for the student's own class, with the type in words:
«تعطیل رسمی» or «تعطیلی غیرمنتظره».
- If an event is still «طبق برنامه» on a closed day, the day says «مدرسه تعطیل است؛ این کلاس آنلاین برگزار می‌شود».
- A closure of some bells only is shown as «بخشی از روز تعطیل است». `Closures` can't answer that yet, so it gets one small
  read method.
- A holiday on a Thursday or Friday isn't shown, because the school calendar gives those days no closures.

**D13. The announcement mark.** «اطلاعیه دارد» appears only when the dashboard would show that announcement to this
student now: live, in their audience and not closed by them. It leads to the dashboard. Otherwise a family would follow the
mark and find nothing.

**D14. Director filters.** `?type=` (all event types, so «آزمون» is one choice) and `?grade=`, on the existing page.
Announcements use the grade only. The grade also narrows an item's numbers by class, as the branch does today. An unknown
value is ignored, as elsewhere in the panel.

## 2. Part A outline

**Models and migrations** (additive; no existing row is changed)

| Migration | Effect |
|---|---|
| `0009_event_links` | Creates `online_classes_onlineeventlink` with its constraints |
| `0010_access_cleared_at` | Adds `cleared_at` (null) and replaces the constraint. Every existing row satisfies the new one |

**Rollback:** the Phase 2 code should run on the migrated tables, because the new column is nullable and the new table is
unknown to it; I will test that. It would treat a cleared row as an empty row. Reversing 0010 is refused by the database
while cleared rows exist, so they would have to be deleted first. Cleared data can't be brought back except from a backup.

**Code**

| Where | What |
|---|---|
| `models/link.py`, `services.py` | The link; saving and deleting it; `clear_access(...)` |
| `audience.py` | One new condition, "reaches nobody outside these classes", from the same code as `reaches_classes` |
| `permissions.py` | D3 as one function, used by the panel page and the report's button |
| `selectors.py` | The archive's range, the past cards' links (one query), the archive page, where a link leads |
| `models/access.py`, `series.py` | `cleared_at`; the two meanings of "has a row" (D9); the fix of D7 |
| Admin | Links as rows on an ended event's page. They never mark an occurrence «جدا از سری» |

**URLs**

| URL | Who | Notes |
|---|---|---|
| `/student/online/archive/` | Student | Filters: درس, ماه and «فقط با ضبط یا کارنامه». 20 per page, plain GET, fixed query count. No access row is read |
| `/student/online/links/<id>/` | Student | 404 outside the audience, the range or an ended event. Expired: back with «مهلت دیدن این ضبط تمام شده است». Otherwise a redirect with the join view's headers |
| `/online/manage/events/<id>/links/` | Teacher, supporter (D3) | List and add; edit and delete below it. Delete is POST only |

`available_until` includes that whole day in Tehran. It closes our URL only: a family that already has the outside address
can still open it, and the form's help text says so.

**Command:** `clear_online_access`, a dry run unless `--apply`.
- It prints one line per event and series (id, end date, number of rows) and totals, never a name or a value.
- It works in batches with the event or series locked, and checks again under the lock that it has ended.
- A second run clears nothing. `updated_by` and `updated_at` don't change, and nothing goes into the change log. Opens stay.

**Documentation of the command:** how to run it by hand, a line for the server's cron, and that database backups still hold
the old secrets until they are deleted themselves.

## 3. Part B outline

- **`/student/online/calendar/?month=1405-10`**, no migration. Previous and next month are links within the academic year
  (up to the current month if that is later). An invalid month is a 404, like an unknown tab.
- **One list of days in the HTML:** a seven-column grid from Saturday on wide screens, and an agenda without empty days on
  phones. No JS.
- **Queries:** a fixed maximum: enrolment, the month's events (marks and announcement flag in the same query), postponed
  events and closures.
- **Student page:** «تقویم» and «آرشیو» beside the three tabs. Each card gets an anchor for the calendar's links.
- **Director:** two fields in the page's filter; still GET only, with no names.

## 4. Tests

**Part A**
- **Links:** ended, cancelled, postponed and moved events; one «کارنامه»; http and `user@` links; the expiry day at midnight
  in Tehran; last year's event by its id; another class's link by its id.
- **Series:** a sync leaves links alone, and saving a link from the admin or a panel doesn't detach the occurrence.
- **D3:** owner, subject teacher, another subject's teacher, a shared event, another teacher's link, supporter, student,
  director, a superuser teacher, and forged ids.
- **Changed class:** what appears and what disappears.
- **Retention:** the day before and the day of the limit; postponed events; series with a detached later occurrence; an
  occurrence's own row beside its series' row; the dry run writes nothing; the second run; no value in the output; opens and
  change log unchanged; re-encryption, import and forms with cleared rows; the constraint in the database.
- **Query counts** for the archive and the past tab. Changed locks are updated with the reason.

**Part B**
- Months of 29, 30 and 31 days, the edges of the year, and an event at midnight.
- Official and unplanned closures, partial closures, and closures of another branch or grade.
- No secret in the HTML, marks not cleared, the announcement mark, and fixed query counts.
- The director's filters alone, combined and invalid.

Affected tests run while I work, and the full suite runs on PostgreSQL once at the end of each part. New pages are checked
at 1280 and 375 px. Migrations are run on the test database and a scratch SQLite copy, forwards and backwards.

## 5. Documents

`docs/apps/online_classes.md`, `docs/apps/student.md` if it exists, `docs/apps/director.md`, `docs/database.md`, the
Mermaid diagram, the changelog and one report per part. **ADR-030** records the archive's access rule, who may add links,
and retention. ADR-027's "kept until someone deletes them" is marked as replaced.

## 6. What I will not touch

- Production, and the local Docker database.
- Any existing row: the command isn't run with `--apply` outside tests.
- Out of scope: platform APIs, notifications, payments, parents, per-student results.
- Parents later: the new student functions take a student's profile, not the logged-in user, so nothing here blocks them.
