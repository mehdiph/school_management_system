# Plan: online classes and announcements, Phase 2 of 3

Status: **approved 2026-11-17** with D3 extended, D4, D12 and D13 changed, and the policy items decided (see §1).
Planned in two parts, implemented and merged separately:

- **Part A (admin and student side):** §1 series, §2 groups, §3 «جدید» / «تغییر کرد», §4 open tracking, §5
  acknowledgements. Reports are in the Django admin only. Branch `feature/online-phase2-a`, from `main` after
  approval. I stop for your review after Part A, and Part A is merged into `main` on its own, **and only after the
  full suite passes on PostgreSQL**.
- **Part B (other panels):** §6 authoring by teachers and supervisors, and the open and acknowledgement reports in
  their panels. Branch `feature/online-phase2-b`, from `main` after Part A is merged.
  **Detailed outline and decisions (D20–D28): §6 at the end of this file, approved 2026-12-23.**

Builds on Phase 1 (`2026-11-online-classes*`), the allowed-domains fix (`2026-11-online-domains*`), the audience
lists (`2026-11-online-audience-lists*`), `docs/apps/online_classes.md` and ADR-027. Still no notifications and no
scheduler.

## 0. Baseline and findings

| Run on `main` (f870e93) | Result |
|---|---|
| Full suite, PostgreSQL (run 2026-11-17 after the address-pool fix) | **1349 tests OK**, none skipped, 19.8 min. No failures. |
| Full suite, SQLite | **1349 tests OK** (1 skipped: `scheduling/test_conflicts.py`'s `select_for_update` test, which SQLite can't run), 19.6 min. No failures. |

The first PostgreSQL attempt was blocked: the VPN interface `singbox_tun` held `172.18.0.1/30`, inside the compose
network. On 2026-11-17 Docker's default address pool on the laptop was moved to `10.210.0.0/16` (`/etc/docker/daemon.json`,
local machine only) and the compose network recreated, so the database is reachable with the VPN on.

Findings from reading:

1. **The calendar's sync already has one entry point for closure changes.** Every closure write (admin save and
   deactivate, quick closure, Excel import, `sync_calendar_sessions`) ends in
   `academic_calendar.services.sync_cancelled_sessions`. Timetable changes reach it too, through
   `sync_class_subjects` with `class_subjects=`. A signal sent from there when `class_subjects is None` lets
   occurrences follow closures, and `academic_calendar` never imports this app (D4).
2. **Closures are per class, and audiences aren't.** A `CalendarEvent` covers classes by year, branch and grade,
   and optionally by bell. An online occurrence reaches whatever its audience reaches, possibly several branches.
   A closure that covers some of those classes and not others needs a rule (D4).
3. **Thursday and Friday:** the calendar gives closures no effect on those days, and the timetable refuses new
   Thursday slots. Online classes may differ (D6, policy).
4. **Personal rows are keyed to one event.** The unique `(event, student)` constraint, the importer, the reveal
   page, `reencrypt_online_access`, the audience list's `access_id` subquery and the student page's row query all
   assume `event`. Series-level rows must fit into these paths, not into copies of them (D3).
5. **Locked query counts that this changes:** the event page (25), the announcement page (19), the audience list
   page (18), and the student online page (`LOCKED_PAGE_QUERIES = 13`). The sidebar badge (§3) adds queries to
   every student page that renders the sidebar, so other apps' student tests with locked counts change too. Every
   lock is updated with the reason in the test, never removed.
6. **On deploy, every upcoming event would be «جدید» to every student** unless the rule limits it, since no
   last-seen rows exist yet (D10).
7. **`student.context_processors.student_info`** reads an enrolment with its own rule (newest active), not
   `current_enrollment`. The badge uses `current_enrollment`, as the online pages do. I won't change
   `student_info`.

## 1. Decisions (please confirm)

### Recurring classes (§1)

- **D1, concrete occurrences.** A series (`OnlineSeries`) generates real `OnlineEvent` rows, one per date, each
  with `series` and `occurrence_date` (unique together).
  - **Why concrete:** opens, acknowledgements, the change log, last-seen rows and access rows all need an event id.
    `audience.visible_to`, the tabs, the student cards and the admin keep working unchanged, and an occurrence can
    be edited or cancelled like any event. A year of a twice-weekly class is about 60 rows.
  - **Rejected, virtual occurrences** (a rule plus an exceptions table): every reader would need to expand dates,
    and anything recorded per occurrence would have to key on (series, date) instead of an event.
  - **Generation:** the whole date range at once, no horizon. Only occurrences that haven't ended yet are created,
    so a series entered mid-week doesn't make past rows.
- **D2, what a series edit changes.** "Future" means not started yet; started occurrences never change.
  - **Fields taken from the series:** title, type, platform, subject, class subject, description, access mode,
    link, leads, start and end time, and audience (including groups).
  - **Fields the series never changes:** an occurrence's status and status note, and its `is_active`.
  - **Editing an occurrence on its own** marks it «جدا از سری» (`detached`). The series then leaves its fields
    alone; status and closures still apply. The occurrence page shows this and offers «برگرداندن به سری», which
    applies the series' current values again.
  - **Dates that drop out** (a shorter range, a weekday removed): future occurrences that aren't detached are
    deactivated (`is_active=False`; events are never deleted). Detached ones are kept and listed as a warning on
    the series page.
  - **One time for all weekdays.** A class at different times on different days is two series.
  - **Range:** inside one academic year (the one containing the start date), so closures can be read for it.
- **D3, personal access for a series.** `OnlineEventAccess` gets a nullable `series` beside `event`.
  - **Constraints:** exactly one of the two is set, plus unique `(event, student)` and `(series, student)`, each
    conditional.
  - **The rule:** for occurrence O of series S and student X, the row used is **O's own row for X if there is one,
    otherwise S's row for X**. The whole row wins, not field by field, because merging a link from one row and a
    password from another would confuse everyone.
  - **Where series rows are managed:** the series page's audience summary and list page («با ردیف / بدون ردیف»,
    «افزودن ردیف» with `next`), the Excel template and import on the series page, reveal, and
    `reencrypt_online_access`. All of these reuse the existing code with a row owner (event or series) in place of
    the event.
  - **An occurrence's counts:** a student without a row is one with neither an occurrence row nor a series row.
  - **The student page** still reads all of a student's rows in one query (`event in … OR series in …`).
  - **Clearing rows:** «حذف دسترسی‌های شخصی» on a series works once its last occurrence has ended.
  - **Changes to a series row (added at approval):** a change to a series-level row records an «اطلاعات ورود» change
    for that student on **every future, non-detached occurrence that uses that row**. Occurrences where the student
    has their own row are skipped, so «تغییر کرد» appears only where the change applies.
  - **Rejected, a separate `OnlineSeriesAccess` table:** it would need a second reveal page, re-encryption, masking
    and import path.
- **D4, closures (changed at approval, policy).** Online classes are often held *because* the school is closed (air
  pollution, snow), so the closure's type decides:
  - **«تعطیل رسمی» (official holiday):** a whole-day closure that covers every class of the audience cancels the
    occurrence.
  - **«تعطیلی غیرمنتظره» (unplanned closure):** the occurrence is **not** cancelled by default. The series has an
    option, «در تعطیلی‌های غیرمنتظره لغو شود» (`cancel_on_unplanned`, default off). When it's on, the same
    whole-day, every-class rule applies.
  - **A closure whose type changes later** (or that is deactivated, edited or imported) goes through the same sync,
    so its occurrences follow the new type.
  - **The signal:** `academic_calendar` gets one signal, `closures_synced(start, end, academic_year)`, sent by
    `sync_cancelled_sessions` inside its transaction when it wasn't narrowed to class subjects.
    `online_classes` connects to it, so `academic_calendar` doesn't import `online_classes`. A dry run of
    `sync_calendar_sessions` rolls back both together.
  - **When a day counts as closed:** a closure that applies by its type (above) cancels an occurrence when one active
    **whole-day** closure (no bell scope) covers **every class** its audience reaches on that date, read through
    `Closures`.
  - **Bell-scoped closures** are ignored, because online times aren't bells.
  - **A closure covering only part of the audience** leaves the occurrence scheduled. The series page lists it as
    «تعطیلی بخشی از مخاطبان», naming the closure's type («تعطیل رسمی» or «تعطیلی غیرمنتظره»), so the admin can cancel it
    by hand or narrow the audience. This warning applies to both types, including unplanned closures on a series
    with the option off.
- **D5, cancelled by a closure versus by hand.**
  - **Cancelled by a closure:** status «لغو شده», the closure's title as the note, and `closure` set to that
    `CalendarEvent`.
  - **When the closure goes away,** the occurrence returns to scheduled and its note is cleared, but only if it
    still points at that closure and nobody changed its status since.
  - **A status set by hand** (`status_by_hand`) is never changed by the sync, either way.
  - **The command:** `sync_online_series [--series ID] [--dry-run]`, idempotent, on the `sync_calendar_sessions`
    pattern. It runs generation and closures, and a second run reports no changes.
- **D6, Thursday and Friday [policy, approved as proposed].**
  - **Proposed:** a series may include Thursday and Friday (online extras often fall on the weekend), and the form
    shows a note when it does.
  - **Closures there:** none, which follows the calendar's own rule that closures have no effect on those days.
  - **The alternative:** refuse Thursday, as the timetable does.

### Groups (§2)

- **D7, groups as a target.**
  - **The model:** `StudentGroup` (name, branch, academic year, members, active, description).
  - **The target:** `AudienceTargets.groups` is one more M2M, and `audience.py` gets one more term ("the student is a
    member of a selected active group of the current year"). The term is added in `visible_to`,
    `reached_enrollments`, `touching_branches` (the group's branch), `wholly_within` (every group in the admin's
    branches) and `targets_problems`.
  - **The current-enrolment rule still applies,** so a member who has left receives nothing.
  - **Members:** they must be currently enrolled in the group's branch when added. A member who later moves branch
    stays listed but is shown as «خارج از شعبه‌ی گروه» on the group page.
  - **Breakdown, summary and list page:** the per-class counts include group members with no extra code, because
    they come from `reached_enrollments`. The «مخاطبان» column names the groups.
- **D8, the groups picker.** Autocomplete from the start, scoped to active groups of the current year in the admin's
  branches (superuser: all), not checkboxes with a limit to watch. The cost is one select2 field.
  - **The members picker** is the same scoped student autocomplete (`pickers.py`, a new source
    `("studentgroup", "members")`).
  - **The group page** shows a member count and links to a paginated member list, like the audience list page.

### «جدید» and «تغییر کرد» (§3)

- **D9, the change log** (`OnlineEventChange`: event, kind, the student for a personal-row change or nobody for
  everyone, who, when, and old and new text).
  - **What it records:**

    | Kind | Changes | Values stored |
    |---|---|---|
    | زمان | start, end | old → new |
    | لینک | event link, platform | `••••••` only |
    | وضعیت | status | old → new, with the note |
    | اطلاعات ورود | a personal row's link, username, password or code | `••••••` only; for that student only |

  - **Where changes come from:** every write path calls one service function: the admin, a series sync, a closure
    sync, access rows (inline, add page, import), and Part B's pages.
  - **Who:** a sync's changes are recorded with no user and the reason «تقویم» or «سری».
  - **Where it shows:** the event page lists the latest changes in a closed `<details>`, at a fixed query cost.
- **D10, «جدید» / «تغییر کرد: زمان / لینک / وضعیت / اطلاعات ورود».**
  - **What a student sees:** an event they have never seen is «جدید», but only if it was created within
    `ONLINE_NEW_DAYS` (proposed 7). Otherwise it is «تغییر کرد: …», listing the kinds recorded since they last saw
    it.
  - **Why the 7-day limit:** it stops the deploy from marking every existing event new (finding 6).
  - **When an event counts as seen:** when its card is rendered on `/student/online/`. That is
    `OnlineEventSeen(event, student, last_seen_at)`, one row per pair, written by one bulk upsert per page load,
    and only when a shown card was new or changed. The dashboard card shows the marks but doesn't clear them, so a
    parent who taps through still sees what changed.
  - **Queries:** the flags are subqueries in the existing events query, adding none. The write adds one, and only
    when needed.
- **D11, the sidebar badge.** «کلاس‌های آنلاین» shows a count of the events that are new or changed for the student and
  are live, start within the next `ONLINE_BADGE_DAYS` (**7**) days, or are postponed.
  - **Changed 2026-12-23, after Part A was merged:** it counted every upcoming event, so a new weekly series added all
    its occurrences to the badge at once.
  - **How it's computed:** a lazy context value (`SimpleLazyObject`, like `blog_can_write`), read only in the
    student branch of the sidebar.
  - **Cost:** two queries (the current enrolment, then one count) on student pages that render the sidebar, and
    none elsewhere.
- **D12, the urgent banner offer [policy, N decided at approval].**
  - **The checkbox:** «ساختن اطلاعیه‌ی فوری برای مخاطبان این رویداد» appears on the event form when the admin has
    `add_announcement`. It's acted on only if the time, link or status changed and the event starts within
    `ONLINE_URGENT_CHANGE_HOURS` (**72**, so a Wednesday change to a Saturday class still gets the offer). In any other case it does nothing, and a message says why.
  - **The banner it creates, in the same transaction:**
    - level «فوری», linked to the event;
    - the event's audience (groups included);
    - shown from now until the event's end;
    - the text names what changed («زمان این کلاس تغییر کرد»), never a link or a secret.

### Opens and acknowledgements (§4, §5)

- **D13, the join view.** `/student/online/<id>/join/` records the open and then redirects.
  - **Which rules it checks:** the same function the card uses (audience, current enrolment, join window, status).
  - **Outside the audience or without a current enrolment:** 404 (changed at approval).
  - **In the audience but outside the rules** (changed at approval): a redirect to `/student/online/`, never
    external, with a short, plain message saying why:

    | Case | Message |
    |---|---|
    | Not open yet | «زمان ورود به این کلاس هنوز نرسیده است.» |
    | Ended | «این کلاس تمام شده است.» |
    | Cancelled | «این کلاس لغو شده است.» |
    | Postponed | «این کلاس به تعویق افتاده است؛ زمان جدید اعلام می‌شود.» |
    | Personal, no row | «لینک شما هنوز ثبت نشده؛ با مدرسه تماس بگیرید.» |
    | Info only | «این برنامه لینک ورود ندارد.» |

    The word «کلاس» follows the event's type («آزمون», «جلسه»).
  - **Nothing is recorded as an open** in either of these cases.
  - **Response headers:** `Cache-Control: no-store` and `Referrer-Policy: no-referrer`.
  - **No personal link in our own URLs or logs.** Our own URL carries only the event id. Nothing the app logs
    contains the target.
  - **«آزمایش ورود»** goes through the same view with `?test=1`. That is checked against the credentials window and
    isn't counted as an open.
  - **What's stored:** `OnlineEventOpen(event, student, first_opened_at, last_opened_at, count)`, one row per pair.
    Updates use `F()`, with `get_or_create` on the unique pair for the first open.
- **D14, the open report** (Django admin, in Part A).
  - **Where it lives:** in the existing summary, breakdown and list page. Counts are «مخاطب · باز کرده · باز نکرده»,
    plus «بدون ردیف» for personal events.
  - **The list page:** a filter «باز کرده / باز نکرده», and «خروجی اکسل» exporting the current filters with
    names, codes, class, first and last open, and count.
  - **Who sees it:** the superuser, and staff with a new permission `online_classes.view_open_report` (granted by
    hand), always within their branches (audience-lists D1).
  - **The page says** «باز کردن لینک به معنی حضور در کلاس نیست».
- **D15, acknowledgement.** `Announcement.requires_ack` and `AnnouncementAck(announcement, student,
  acknowledged_at)`, unique per pair.
  - **On the banner:** «متوجه شدم» is a plain POST form, so it works without JS. While not acknowledged, the banner
    can't be closed.
  - **Pressing it acknowledges and, if the banner may be closed, also closes it** (one tap for a parent). An
    urgent banner stays, showing «تأیید شد», until its window ends.
  - **Order:** unacknowledged banners come right after urgent ones, so the cap can't hide them.
  - **The report:** the same summary and list page pattern, with «تأیید کرده / تأیید نکرده» and Excel. Permission:
    `online_classes.view_open_report` covers both reports.

### Part B (§6)

- **D16, the authoring area.** «کلاس‌های آنلاین من» lives in each role's shell (`panel_base`, as the blog's «نوشته‌های من»):
  `/online/manage/…` views in this app, using the same forms, `audience.py` and services as the admin.
  - **Teachers:** events only. The audience is classes of their active class subjects in the current year, with
    optional excluded students from those classes.
  - **Supervisors:** events and announcements. The audience is their `SupervisorScope` classes.
  - **Editing:** each edits and reports only on items they created and still own by these rules.
  - **Platforms** stay admin-only, chosen from the active ones.
- **D17 [policy, approved as proposed], announcements by supervisors.** Proposed: they show without approval, but are limited to «اطلاع‌رسانی» and
  «مهم» (no «فوری»), with no image. The alternative is admin approval (a `pending` status and an admin queue).
- **D18 [policy, approved as proposed], personal rows by teachers.** Proposed: teachers and supervisors may enter rows and import Excel
  for their own personal events, but never reveal (reveal stays `view_access_secret`, admin only).
- **D19 [policy, approved as proposed], the director.** Proposed: yes, read-only and GET-only (ADR-020). Per-event open and acknowledgement
  counts by class, with the director's `?branch=` filter; no names list and no export. The alternative is not to
  show them.

## 2. Implementation outline

### Part A

- **Models and migrations** (`online_classes` 0003…, schema only, no data written):
  - **New models:** `StudentGroup`, `OnlineSeries` (an `AudienceTargets` subclass), `OnlineEventChange`,
    `OnlineEventSeen`, `OnlineEventOpen`, `AnnouncementAck`.
  - **`groups` M2M on `AudienceTargets`:** this adds tables for events, announcements and series.
  - **`OnlineEvent`:** `series`, `occurrence_date`, `detached`, `status_by_hand`, and `closure` (FK to
    `academic_calendar.CalendarEvent`, `SET_NULL`).
  - **`OnlineEventAccess`:** `event` becomes nullable, plus `series`, with the constraints in D3.
  - **`Announcement`:** `requires_ack`.
  - **New permission:** `view_open_report`.
- **audience.py:** the groups term, applied in both directions and in the branch rules. `access_rows(item)` (an
  occurrence's rows plus its series' rows, or a series' rows) replaces `_has_row` and the list page's subquery.
  `breakdown` and `students` take optional open and ack annotations, still one aggregate query.
- **Services:**
  - **`series.py`:** `sync_series(series)` and `sync_closures(start, end, year)`, both idempotent, under a row lock
    on the series.
  - **`changes.py`:** `record(event, before, after, user)` and `urgent_banner(...)`.
  - **`services.py`:** `record_open`, `acknowledge`, `mark_seen`.
- **`academic_calendar`:** the `closures_synced` signal, sent in `sync_cancelled_sessions`. No other change there.
- **Management command:** `sync_online_series`.
- **Admin:**
  - **Series:** fields, audience (mixin), «پیش‌نمایش تاریخ‌ها» on save (created, updated, deactivated, cancelled
    by closure, partly closed), occurrences list linked, rows, import.
  - **Groups:** the members picker and member list.
  - **Event page:** detached / back to series, the change log, the urgent checkbox, and open counts.
  - **Announcement page:** `requires_ack`, ack counts.
  - **List pages:** the open and ack filters and the Excel export.
- **Student side:**
  - the join view, and cards linking to it;
  - «جدید» and «تغییر کرد» marks;
  - the «متوجه شدم» form;
  - the sidebar badge (`online_classes.context_processors.unseen`).
- **Settings:** `ONLINE_NEW_DAYS` (7) and `ONLINE_URGENT_CHANGE_HOURS` (72), read in one place.

### Part B

Authoring views, forms and templates in `online_classes` (`authoring/`, permissions in `online_classes/permissions.py`),
sidebar items in the teacher and supervisor sidebars, report pages in each shell, and (if D19 is approved) one
director page. The detailed outline is §6 below.

## 3. Tests (Part A)

- **Series:**
  - generation is idempotent (a second sync changes nothing; the same for the command, with and without
    `--dry-run`);
  - weekday and date edges;
  - only future occurrences are created or changed; started ones stay as they were;
  - detached occurrences are left alone; «برگرداندن به سری» applies the series again;
  - dates that drop out are deactivated;
  - the academic-year range check.
- **Closures:**
  - create, edit, deactivate and import a closure, and check that occurrences follow it;
  - a partial closure keeps the occurrence and warns;
  - bell-scoped closures are ignored;
  - both closure types: official cancels; unplanned cancels only with `cancel_on_unplanned`, and warns either way when
    partial;
  - a closure whose type is changed afterwards (official → unplanned and back) moves its occurrences;
  - a status set by hand is never changed;
  - `academic_calendar` doesn't import `online_classes`;
  - a timetable change doesn't re-sync occurrences.
- **Rows:**
  - the occurrence-over-series rule;
  - a series row change logs «اطلاعات ورود» only on future, non-detached occurrences without their own row;
  - the counts, list page, import and add page on a series;
  - reveal and re-encryption of series rows;
  - the constraints.
- **Groups:**
  - `visible_to` and `reached_enrollments` still agree over the target matrix, with groups added to it;
  - branch rules and forged ids;
  - the group page's size and query count don't grow with the number of students.
- **Changes and seen:**
  - each kind is recorded, with masking;
  - «جدید» and «تغییر کرد» marks;
  - the `ONLINE_NEW_DAYS` boundary;
  - one write per page, and none when nothing is new;
  - the badge's count and its fixed query cost;
  - the urgent banner offer inside and outside N hours, and without permission.
- **Opens:**
  - the join view: outside the audience or without a current enrolment → 404; in the audience but before the window,
    after the end, cancelled, postponed, personal with no row or info-only → a redirect to `/student/online/` with
    the right message, never external; no open recorded in either case;
  - the test mode;
  - the counters;
  - no personal link in the HTML, in our URLs or in any log record;
  - the report's branch scope, permission and Excel.
- **Acknowledgements:**
  - can't dismiss before acknowledging; acknowledging is idempotent;
  - a 404 outside the audience;
  - the report.
- **Locked query counts:** each lock is updated with its reason and checked for the same count with 3 and 60
  students.
- **Runs:** the full suite on PostgreSQL and on SQLite, one at a time.

## 4. Verification and what I won't touch

- **Migrations:** `makemigrations --check`, then the migrations applied forwards and backwards on a scratch SQLite
  copy and on the test database. Each one is reversible. The `event` column becomes nullable without touching
  rows.
- **Browser check:** headless Chrome at 1280 px and 375 px on the series page, the group page, the event page, the
  list pages, the student online page and the dashboard.
- **What I won't touch:**
  - any `academic_calendar` behaviour beyond the one signal;
  - holiday sessions;
  - `student_info`;
  - the local Docker database and production;
  - existing rows of any kind.
- **Docs:** `docs/apps/online_classes.md`, `docs/apps/academic_calendar.md` (the signal), `docs/database.md` and
  `docs/database-mermaid.md`, a new ADR-028 (series, groups, change tracking, opens and acknowledgements),
  `docs/changelog.md`, and the report `docs/plans/2026-11-online-classes-phase2.md`.
- **Deploy notes in the report:** everything on `main` up to f870e93 is deployed on the server, so Part A's
  migrations (`online_classes` 0003…) are the only pending ones at its deploy. The notes cover the backup,
  migrations, `collectstatic`, permissions to grant by hand (`view_open_report`), and briefing admins and families on
  «جدید» and «متوجه شدم».

## 5. Progress (Part A, on `feature/online-phase2-a`)

Updated with each commit. "Done" means code, migration and passing tests. The three §1 steps share one
commit: the series admin, the access admin and the closure sync touch the same files.

| Step | State | Commit |
|---|---|---|
| §2 Groups: model, `groups` target and term in `audience.py`, branch rules, scoped pickers, group admin and member list (migration 0003) | done | `34a4bcc` |
| §1 Series: model, occurrences, generation on save, detach / «برگرداندن به سری», `sync_online_series` (migration 0004) | done | `4e62a95` |
| §1 Series-level access rows (owner field, import, list page, add page, reveal, re-encryption; migration 0005). The change-log entries of D3 come with §3 | done | `4e62a95` |
| §1 Closures through `closures_synced` (by type, `cancel_on_unplanned`, partial warning) | done | `4e62a95` |
| §3 Change log, «جدید» / «تغییر کرد», sidebar badge, urgent banner offer (migration 0006) | done | `2d832d0` |
| §4 Join view, opens, open report and Excel (migration 0007, permission `view_open_report`) | done | `178de1e` |
| §5 Acknowledgements and their report (migration 0008) | done | `9cf2039` |
| Docs, report, full PostgreSQL and SQLite runs, browser check | done (1 blog failure, also on main; see report §7) | a68be91 |

## 6. Part B in detail (approved 2026-12-23 with D28 added and D24 changed)

Part A and its follow-ups are merged (`e6f15e2`). Part B adds the panel side of §6 on `feature/online-phase2-b`, created
from `main` after approval. D16–D19 stand as approved; D20–D28 below were approved on 2026-12-23.

### 6.1 Findings from reading the code

1. **The shared code only knows branch scope, and skips every check for a superuser.** `AudienceFormMixin`,
   `OnlineEventAccessForm.clean_student`, `importer.validate` and `audience.targets_problems` all use
   `access.get_accessible_branch_ids`. A teacher's branch is far wider than their classes, so reusing these unchanged
   would let a teacher target any class of the branch with a forged id. The scope must be passed in, and it must apply
   whatever `is_superuser` says (D20).
2. **The Excel import would leak names.** For a code outside the audience it only warns, and the preview prints that
   student's name. In a panel, a teacher could type codes and read back names from anywhere in the branch, and save rows
   for them. In the panels this must be an error that says nothing about the student (D22).
3. **National codes.** The list page searches by them, and the Excel template and report export print them. No teacher
   or supporter page shows a national code today (D23).
4. **The admin's logic lives in admin methods.** The list page (`students_view`), the tracking export, the import flow
   and the save steps (stamps, change log) are methods of `ModelAdmin` classes. The panels can't reuse them until they
   are moved into plain functions. This is a move, not a rewrite: the existing admin tests must pass unchanged (6.3).
5. **Occurrences carry the series author's `created_by`.** An admin who is also a teacher would "own" occurrences of an
   admin series, so ownership must exclude anything with a `series` (D21).
6. **`core.selectors.teacher_class_subjects` doesn't check that the teacher's assignment is still active**, and
   `SupervisorScope.classes()` isn't limited to the current year or to active classes. Both are narrowed in the new
   permissions module; the originals don't change.
7. **The teacher shell and the shared sidebar are separate templates** (`teacher/base.html`; `base.html` +
   `partials/sidebar.html`), as in the blog's «نوشته‌های من». The new pages follow that pattern.

### 6.2 Decisions (approved)

- **D20, one scope object, passed in.** `online_classes/permissions.py` gets `PanelScope(user, role, class_ids)`,
  built once per request:
  - **Teacher:** classes of their active class subjects, in active classes of the current year, with an active
    assignment. All their branches together; the class label names the branch.
  - **Supporter:** `SupervisorScope(...).classes()`, limited to active classes of the current year.
  - **Where it's used:** the forms, `audience.targets_problems`, the access form and the importer take an optional
    `scope`. Without one they behave exactly as today (the admin). With one, class rules apply and `is_superuser` gives
    nothing extra.
  - **Who gets in:** `teacher_required` for teachers and `require_supervisor` for supporters, reused. Any other
    role goes where those already send it.
- **D21, what counts as "own".** One queryset, `permissions.own_items(scope, model)`, from which every panel view
  starts; anything else is a **404**:
  - `created_by` is the user, and there is no `series`;
  - the audience is only `classes`, at least one, all inside the scope. Whole school, branches, grades, groups or
    listed students (added by an admin later) put it outside;
  - for an announcement, also: the level isn't «فوری».
  - **An item that has left the scope** (a class reassigned, an admin widened it) is listed by title only, with
    «خارج از کلاس‌های فعلی شما؛ برای تغییر با مدرسه هماهنگ کنید» and no links. It stays visible to families until
    the admin changes it.
  - **Rejected, still editable for the classes that remain:** the author would be changing something for classes they no
    longer have.
- **D22, rows in the panels.** The add form offers only students in the event's audience who have no row. The import
  treats a student outside the audience as an **error**, with the same message as an unknown code («دانش‌آموزی با این
  کد در مخاطبان این رویداد نیست.») and no name. The admin's import doesn't change.
- **D23, no national codes in the panels [policy].** Search is by name and student code. The panel's template and
  export leave the national code column blank or out. The importer still accepts one in an uploaded file.
- **D24, excluding students.** D16 allows excluding students of the author's classes. Proposed: a «نشان نده» button
  (POST) beside each student on the item's student list, with «برگرداندن» for those excluded, instead of a picker on the
  form.
  - **Why:** a teacher can have hundreds of students, and one checkbox each is what made the admin page unusable. A
    picker would also need a second autocomplete endpoint to secure.
  - **Who is named (changed at approval):** «برگرداندن» lists only excluded students **currently enrolled in the item's
    classes**. Others (excluded by an admin, or moved to another class since) are never named, and posting their id is
    a 404. Their exclusion stays as it is.
  - **The cost:** an exclusion is made after the first save. To exclude before anyone sees the item, save it with
    «فعال» off first.
- **D25, form fields.**

  | | In the panel | Left out (admin only) |
  |---|---|---|
  | Event | title, type, platform (active ones), class subject (own; its class must be selected), start, end, description, access mode, link, both leads, status and note, active, classes | subject (filled from the class subject), every other target, series |
  | Announcement (supporters) | title, text, level (two), button, related event (own events only), from, until, dismissible, «متوجه شدم», active, classes | «فوری», images, priority, pinned, every other target |

  - **No urgent banner offer** in the panels, because D17 gives authors no «فوری». A changed time or link still shows
    «تغییر کرد» to families, since saves are recorded in the change log.
  - **A supporter has no class subject field:** it is the teacher's own lesson.
- **D26, reports for the author's own items** need no `view_open_report`: owning the item is the permission. They
  show opens, acknowledgements and missing rows by class, the names list with filters, and Excel. The
  `view_open_report` permission stays the admin's rule.
- **D27, the director's page (D19).** Two GET-only pages under `director_required`:
  - `/director/online/`: a tab each for today, upcoming and past (the student tabs' rule, so past means
    `ONLINE_PAST_DAYS`), plus announcements on display that ask for «متوجه شدم». Filtered by `?branch=`, paginated.
  - `/director/online/event/<id>/` and `/director/online/announcement/<id>/`: counts by class, inside `?branch=`.
  - No names, no links to join, no export, no access data beyond the number without a row.

- **D28, reports on items the author didn't create (added at approval).** «گزارش کلاس‌های من» covers every active item
  whose audience reaches a class in the author's `PanelScope`, whoever created it and however it's targeted (class,
  branch, grade, group, listed student, whole school), series occurrences included.
  - **Read-only:** the list, the counts, the names and the Excel cover only students of the author's own classes.
  - **Teachers, per class:** an event with a class subject or a subject shows for a class only if the teacher teaches
    that subject **in that class**. One with neither shows for all their classes. A class subject is matched by its
    subject, so a lesson handed to a new teacher keeps its reports. If the teacher teaches the subject in one of two
    reached classes, only that class's students appear.
  - **Supporters:** every such event, and announcements that ask for «متوجه شدم», for their classes.
  - **Never on these pages:** edit, exclude, access rows (not even who lacks one), join links or secrets. An item
    outside this rule is a 404.
  - **The time range:** events use the student tabs (today, upcoming, past `ONLINE_PAST_DAYS`); an event's own report
    page has no time limit.

**Not in Part B:** series, groups and duplicating from the panels; deleting anything; revealing a secret anywhere
outside the admin.

### 6.3 Implementation outline and commits

No migration and no new setting are expected. `created_by` already exists and is indexed.

1. **Move shared logic out of the admin, no behaviour change.**
   - `online_classes/reports.py`: `Tracking`, the student list (counts, filters, page, lines) and the Excel export.
     The admin's `students_view` and `tracking_export` call it.
   - `importer.py`: the preview → confirm flow as one function, returning a result the view renders.
   - `services.py`: `save_event` / `save_announcement` (stamps, snapshot and change log), called by the admin's
     `save_model` too.
   - The bodies of `audience_students.html`, `_audience_report.html` and `access_import.html` become shared partials,
     with the URLs passed in.
2. **Scope and ownership.** `permissions.py` (D20, D21); `audience.py` gets the class-scope form of `wholly_within`
   and `targets_problems`, so it stays the only reader of targets; `scope` in the forms and the importer.
3. **Events for teachers and supporters.** Subclasses of the admin forms with fewer fields; list, add and edit pages;
   sidebar items.
4. **Student list, exclusions, reports and Excel** in the panels.
5. **Reports on others' items (D28)**, in their own commit, with forged-id tests.
6. **Personal rows:** add, edit (secrets write-only, placeholder «ثبت شده»), template and import.
7. **Announcements for supporters** (their reports by the same code).
8. **The director's pages**, reading through `audience.breakdown`.
9. **Admin:** a «ثبت‌کننده» column on events and announcements, so the school can see what the panels create.
10. **Docs and report**, full PostgreSQL run. The branch is pushed after every commit.

| URL (`/online/manage/…`, namespace `online_manage`) | Teacher | Supporter |
|---|---|---|
| `events/`, `events/add/`, `events/<id>/` | yes | yes |
| `events/<id>/students/` (`?export=xlsx`), `…/exclude/` (POST) | yes | yes |
| `events/<id>/access/add/`, `…/access/<row>/` | personal events | personal events |
| `events/<id>/access/template/`, `…/access/import/` | personal events | personal events |
| `announcements/…` (list, add, edit, students, exclude) | 404 | yes |
| `reports/`, `reports/event/<id>/` (`?export=xlsx`; D28, GET only) | yes | yes |
| `reports/announcement/<id>/` (`?export=xlsx`; D28, GET only) | 404 | yes |

The row in `…/access/<row>/` is looked up **through the owned event**, so another event's row id is a 404. All pages
are `never_cache`, work without JS and fit 375 px. A separate namespace keeps the student sidebar's active-item rule
(`app_name == 'online_classes'`) correct.

### 6.4 Tests

- **Matrix, for every panel URL, GET and POST:** anonymous, student, director, another teacher, another supporter, a
  teacher of the same class with a different subject, and an admin's item. None may read or change it. A URL list in
  the test is compared with the URLconf, so a new page can't be left out.
- **Forged ids in POST data:** another class (same branch, other branch, last year, inactive); the hidden fields
  `is_whole_school`, `branches`, `grades`, `groups`, `students`, `excluded_students`; another teacher's class subject;
  an inactive platform; another person's event as `event`; `level=urgent`, `is_pinned`, `priority`, `image`;
  `created_by` and `series`. Each is refused or ignored, and the saved row is checked.
- **Forged ids in the URL:** another author's item; an occurrence of a series the user created in the admin; a row of
  another event; a row of a series; a student outside the audience for exclude and add.
- **Others' items (D28):** each target type reaches the right classes and agrees with `reached_enrollments`; the
  subject rule per class, both ways; names, counts and Excel never include another class; a forged class filter, an
  event id outside the scope, an inactive item and an announcement without «متوجه شدم» give nothing or a 404; no
  edit link, join link, access row or secret in the page.
- **Exclusions (D24):** an excluded student who isn't enrolled in the item's classes is never named, and restoring
  them is a 404 that changes nothing.
- **Secrets:** no stored link, password or code appears in any panel page, form error, export, template, message,
  session or log record, for rows entered by the author or by an admin; a blank field keeps the stored value; the
  reveal page is 403 or a redirect for both roles; holding `view_access_secret` changes nothing in the panel.
- **Import:** an outside student and an unknown code give the same message, with no name; a preview sealed for one
  event or user can't be confirmed for another; no national code in the template or export.
- **Scope changes:** a class reassigned, a class subject deactivated, an assignment ended, a new academic year, an
  admin widening the audience: each makes the item title-only at once, and its URLs 404.
- **A superuser with a teacher or supporter role** is held to the same scope.
- **Behaviour:** creating, editing, cancelling; the change log and «تغییر کرد»; the audience on the student page;
  exclusions; reports match `breakdown`.
- **Director:** GET-only (POST is 405), the branch filter, no names, links or export, other roles redirected.
- **Fixed query counts** with 3 and 60 students and with 3 and 30 items; existing locks updated only with a reason.
- **Runs:** affected apps on SQLite per step; the full suite on PostgreSQL once at the end; `makemigrations --check`.
  Headless Chrome at 1280 and 375 px on every new page.

### 6.5 Docs and what I won't touch

- **Docs:** `docs/apps/online_classes.md` (§10.8 replaced), `docs/apps/director.md`, `docs/apps/supervisor.md`, ADR-029
  (panel authoring: scope, ownership, no reveal), `docs/changelog.md`, and a report,
  `docs/plans/2026-12-online-classes-phase2-b.md`.
- **Not touched:** the audience rule itself, the student pages, `SupervisorScope`, `teacher_class_subjects`,
  `attendance`, existing rows, the local Docker database and production.
