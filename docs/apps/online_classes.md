# Online classes and announcements (`online_classes`)

Phases 1 to 3. The admin schedules online classes and exams, weekly series of classes and
announcements; students, and in practice their parents, see them in the student panel. There is no
sending of any kind (no SMS, email or push) and no platform API. Phase 2 adds student groups, weekly
series that follow the school calendar, «جدید» / «تغییر کرد» marks, a counted join link and
acknowledged announcements (§10), and lets teachers and supporters schedule for their own classes from their own
panels (§11). Phase 3, Part A adds recordings, «کارنامه», an archive for the year and the clearing of old personal data
(§12), and Part B a calendar for students (§13). The rules are in ADR-027 to ADR-030; the plans are `docs/plans/2026-11-online-classes-plan.md`,
`docs/plans/2026-11-online-classes-phase2-plan.md` and `docs/plans/2026-12-online-classes-phase3-plan.md`.

**No fields of study (D6).** The school has grades 1–6 and no fields of study. There is no `Track`
model and no schema for one, now or in later phases. Audiences target branches, grades, classes and
students.

**Written for parents.** Parents usually use the panel on behalf of a primary-school child. Everything
a student page says (help, empty states, «لینک شما هنوز ثبت نشده؛ با مدرسه تماس بگیرید») stays short and
plain: say what to do next, with no technical words. Keep this when adding text.

## 1. Models

| Model | Persian label | Notes |
| --- | --- | --- |
| `OnlinePlatform` | پلتفرم آنلاین | Name, logo, colour, join help, support, allowed domains. Data, never code: nothing is hard-coded for a platform |
| `OnlineEvent` | کلاس یا آزمون آنلاین | Audience, moments, status, access mode, join link, leads |
| `OnlineEventAccess` | دسترسی شخصی | One student's link and credentials for one event **or one weekly series**; secrets encrypted; emptied some time after the event (§12.4) |
| `OnlineEventLink` | ضبط یا کارنامه | A recording, or the one «کارنامه», of a held event (§12.1) |
| `OnlineSeries` | کلاس آنلاین هفتگی | Weekdays, one time, a date range in one academic year; generates `OnlineEvent` occurrences (§10.2) |
| `StudentGroup` | گروه دانش‌آموزی | A named list of students of one branch and year; an audience target (§10.1) |
| `OnlineEventChange` | تغییر رویداد | A change students should notice: time, link (masked), status, a personal row (§10.4) |
| `OnlineEventSeen` | | When a student last saw an event's card (§10.4) |
| `OnlineEventOpen` | باز کردن لینک | A student opened the link through «ورود», counted (§10.5) |
| `Announcement` | اطلاعیه | A banner at the top of the dashboard; plain text; may ask for «متوجه شدم» |
| `AnnouncementDismissal` | | One student closed one banner |
| `AnnouncementAck` | تأیید اطلاعیه | One student pressed «متوجه شدم» (§10.6) |

`AudienceTargets` is the abstract base of `OnlineEvent`, `OnlineSeries` and `Announcement`; `EventDetails`
(`models/details.py`) holds the fields an event and a series share (title, type, subject, access mode, link, leads). Moments (`start_at`, `end_at`,
`visible_from`, `visible_until`) are `jDateTimeField`s saved in UTC and compared with `core.moments.utc_now()`,
because on SQLite `django_jalali` stores text with its own offset.

Events are never hard-deleted; `is_active=False` hides one. Announcements can be deleted.

## 2. Audience (`audience.py`)

The only code that reads the target fields, in both directions:

- `visible_to(queryset, enrollment)`: what one student sees (`EXISTS` subqueries, no per-row query).
- `reached_enrollments(item)`: who an item reaches (the admin's counts and lists, missing rows, the import). One
  query: the targets are subqueries on the through tables, not lists read first.
- `breakdown(item, branch_ids=None, event=None)`: the admin's per-class counts in **one aggregate query**, ordered by
  grade level, section, then branch. Totals are summed from the class rows. With a personal `event`, it also counts
  students without an access row (`~EXISTS`); rows of students outside the audience aren't counted. `branch_ids=None`
  means every branch (a superuser).
- `students(item, branch_ids=None, event=None)`: the list page's queryset, with each enrolment's access row id as a
  subquery annotation.
- Both take an optional `tracked` queryset (opens, acknowledgements): `breakdown` counts who has a row in the same
  aggregate query, `students` annotates `tracked_<field>` (Phase 2).
- An occurrence of a series counts its series' rows too: `OnlineEventAccess.objects.applying_to(owner)`, with
  `own_first()` for the row that wins.

- `reaches_classes(model, class_ids)`: a condition for "at least one current student of these classes receives it" (the
  panels' reports and the director's branch filter).
- `wholly_within_classes(queryset, class_ids)`: classes only, all of them in `class_ids` (what a panel author may change).
- `excluded_in_classes(item)`: the excluded students currently enrolled in the item's own classes.
- `breakdown` and `students` also take `class_ids`.

A test runs all three directions over a matrix of targets and requires them to agree.

```
shown = whole school
        OR the student is listed
        OR the student is a member of a listed, active, current-year group
        OR the student's class is listed
        OR (a branch or grade is selected
            AND the student's branch matches, if any branches are selected
            AND the student's grade matches, if any grades are selected)
then remove excluded students (exclusion always wins)
```

Nothing selected means nobody, and the admin gets a warning on save. Branch and grade narrow each other;
classes and students add to the result. The form refuses «کل مدرسه» with other positive targets, and a
student both listed and excluded.

**Who counts as enrolled:** `student.selectors.current_enrollment(profile)`: status active, in the
`is_current` year, in an active class of an active branch; if two years are flagged current, the newest wins.
A student without one sees nothing, even if listed by name. A class change takes effect on the next page load.

## 3. Time rules

Nothing is stored and no job runs; `OnlineEvent.state_at(now)` and the queryset's `in_tab` decide.

| Tab | Contains |
| --- | --- |
| امروز | Not ended, and starts by the end of today (Tehran), live first |
| پیش‌رو | Starts after today, plus every postponed event whatever its stored moments, listed last |
| گذشته | Ended within `ONLINE_PAST_DAYS`, newest first; never a postponed event |

| Status | Shows |
| --- | --- |
| Scheduled | Time, countdown, button in its window |
| Cancelled | Badge and note, no button or credentials; follows the clock through the tabs |
| Postponed | «زمان جدید اعلام می‌شود» in place of a time, note, no button or credentials; stays in پیش‌رو until an admin enters new moments and sets it back to scheduled. The admin's state filter finds forgotten ones |

| Moment | Rule |
| --- | --- |
| Join button opens | `start - join lead` (`join_lead_minutes`, else `ONLINE_JOIN_LEAD_MINUTES`) |
| Credentials open | The earlier of the join window and `start - credentials_lead_hours`; never later than the button |
| Both close | At the end of the event, or at once when it's cancelled or postponed |

`credentials_lead_hours` (default 0, at most 168) is for personal events only; the form refuses it elsewhere,
and a shared link waits for the join window regardless. It never moves the join button. While credentials are
open and the button isn't, the link appears as a small «آزمایش ورود» link beside them. Credentials and links are
sent to the browser only while open: they are not in the HTML before that.

| Access mode | Platform | Event link | The button goes to |
| --- | --- | --- | --- |
| Shared | Required | Required | The event link |
| Personal | Required | Optional | The row's link, else the event link |
| Info only | Optional | Not allowed | No button |

A student with no row on a personal event sees «لینک شما هنوز ثبت نشده؛ با مدرسه تماس بگیرید» at all times, and
never the event link. A personal row needs a link, username, password or code; a note alone isn't a row.

The countdown ticks from seconds sent by the server, not the phone's clock. At the next change (credentials
open, join opens, the event ends) `online.js` fetches `?partial=1` (ADR-015). Without JS the page shows the time
and a refresh link. Buttons are plain `<a target="_blank" rel="noopener noreferrer">`, with no redirect view.

## 4. Student pages

| URL | View | Notes |
| --- | --- | --- |
| `/student/online/?tab=today\|upcoming\|past` | `online_classes:online_page` | `student_required`, `never_cache`; `?partial=1` returns the list |
| `/student/online/<id>/join/` | `online_classes:join` | «ورود» (§10.5): the link, or back to the page with why; `?test=1` for «آزمایش ورود» |
| `/student/online/archive/?subject=&month=&linked=1&page=` | `online_classes:archive` | The year's ended events (§12.2) |
| `/student/online/calendar/?month=1405-08` | `online_classes:calendar` | A month of events and closures (§13) |
| `/student/online/links/<id>/` | `online_classes:link` | A recording or «کارنامه» (§12.2) |
| `POST /student/announcements/<id>/dismiss/` | `online_classes:dismiss_announcement` | CSRF-protected; 403 for urgent or non-dismissible, or while waiting for «متوجه شدم»; 404 outside the student's audience; idempotent; works without JS |
| `POST /student/announcements/<id>/ack/` | `online_classes:acknowledge_announcement` | «متوجه شدم» (§10.6); 404 outside the audience or without `requires_ack`; idempotent |
| `/student/dashboard/` | `student:dashboard` | Banners on top, then the card (`ONLINE_DASHBOARD_ITEMS` items); `?partial=1` returns the card |

Secrets are masked inside `<details>`, so reveal works without JS; JS adds the copy button. Everything comes from
`selectors.py`: four queries at most for the block (enrolment, events, the student's access rows, announcements),
whatever the data. The page's total is locked in `test_student_pages.py` (15 since Phase 2: the sidebar badge adds
two). A load that shows new or changed cards adds one write (§10.4).

**Banners:** `ANNOUNCEMENT_MAX_VISIBLE` at once; urgent first, then those waiting for the student's «متوجه شدم», then
pinned, priority, newest. Dismissed banners
don't use up the cap. Urgent ones can't be closed, and one raised to urgent later shows again despite an earlier
dismissal. A linked event gives the banner a countdown or the event's cancelled or postponed status, but never
its link or credentials. Images are public under `/media/` like every upload, so they must not carry private
content; the admin's help text says so.

## 5. Validators (`validators.py`)

Links must be https with a plain-ASCII host and no `user@host` form, so `https://skyroom.online@evil.com` is
refused. If the platform lists domains, the host must match one or be a subdomain of one. Announcement buttons also
accept internal paths (`/…`, never `//…` or `/\…`). Models, forms and the importer all call this, and templates
check again when rendering (`safe_https_url`, `safe_button_url`, `OnlinePlatform.safe_support_url`), so a bad row
written another way can't produce a dangerous link.

**Invisible marks are removed, not refused** (2026-11). Staff copy links out of Persian messengers, which add
direction marks the admin can't see. `clean_url` runs before every check:

- it trims surrounding whitespace;
- it removes bidi controls and zero-width characters everywhere in the link: U+200B, U+200E/F, U+202A–E, U+2066–9,
  U+FEFF and the Arabic letter mark U+061C;
- it removes ZWNJ (U+200C) from the scheme and host only, keeping it in the path, query and fragment, where Persian
  slugs use it.

The cleaned link is what's stored and what's rendered. This applies to the event's `join_url`, the personal
access `url` (admin form and Excel import), the platform's `support_url` and announcement buttons. The models clean
in `clean_fields`, before the field validators run. A host that still isn't plain ASCII after cleaning is refused
(«دامنه‌ی لینک باید با حروف انگلیسی باشد»), so Persian-script (IDN) domains aren't accepted. Their punycode form
(`xn--…`) is ASCII and passes. A trailing dot in the host (`skyroom.online.`) and the port don't matter when
comparing domains.

**Allowed domains** (`OnlinePlatform.allowed_domains`, one per line; commas and semicolons also separate). On save
(`OnlinePlatform.clean_fields`, so the admin and any `full_clean()` agree), each line is normalised:

- invisible characters (ZWNJ and ZWJ included) and surrounding spaces are removed;
- the scheme, `user@`, path, query, fragment, port, trailing dot, leading `*.` and leading `www.` are removed;
- Persian/Arabic digits become Latin and `۔ ٫ 。 ．` become `.`;
- the line is lower-cased, and duplicates are dropped.

A line that still isn't an ASCII hostname is refused, and each bad line is named in the error. If any line is
refused, the text is kept as typed so the admin can fix it.

`www` is not special when matching: a domain covers itself and every subdomain, and `www.example.com` is stored as
`example.com`. Entering either one accepts `example.com`, `www.example.com` and `class.example.com`. Matching
normalises when it reads too (`split_domains`), so rows saved before this fix (e.g. `www.skyroom.online`) work
without being re-saved. Unusable old lines are ignored when matching.

When a link's host isn't allowed, the error names the host it read and lists the platform's domains: «دامنه‌ی
این لینک (example.com) جزو دامنه‌های مجاز این پلتفرم نیست. دامنه‌های مجاز: skyroom.online (و زیردامنه‌هایشان).»
The same message appears in the event admin, the access rows and the import preview.

## 6. Personal secrets and the key

The password, access code and personal link are encrypted with Fernet (`crypto.py`) in `*_encrypted` columns, read
only through `OnlineEventAccess.read_secrets()`. The username and note are plain. Secrets can't leak through
`dumpdata`, `__str__`, admin history or logs. A row that can't be decrypted shows «با مدرسه تماس بگیرید» and logs an
error without its value; it never returns a 500.

`ONLINE_ACCESS_KEYS` is a comma-separated list in the environment: the first key encrypts, all decrypt. Production
refuses to start without a valid one. Development and tests use a fixed public key.

**If the key is lost, the secrets are gone.** Recovery means importing the files again.

### Generate

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Put the output in `.env` as `ONLINE_ACCESS_KEYS=<key>`, then restart.

### Store and back up

- Keep a copy in the school's password manager or another place only the system admin can open.
- **Back it up separately from database backups.** A dump together with its key exposes every secret, which is
  exactly what encryption prevents. Don't put the key in the database backup, its folder, the repository or a
  message.
- Check after a restore that an old row still opens, by pressing «نمایش» on one.

### Rotate

Do this on a schedule you choose, and at once if the key may have leaked or someone who held it leaves.

1. Generate a new key and put it **first**: `ONLINE_ACCESS_KEYS=<new>,<old>`. Restart. New writes use it; old rows still
   open.
2. Dry run: `python manage.py reencrypt_online_access`. It reports how many rows it would rewrite and writes nothing.
3. `python manage.py reencrypt_online_access --apply`. It works in batches under row locks and doesn't change
   `updated_by` or `updated_at`. A second run rewrites nothing.
4. If it lists rows no key can open, **stop and don't remove any key.** It exits with an error for that reason. Find
   the missing key, or delete those rows and import them again.
5. When it reports the old key is safe to remove: back up the new key, set `ONLINE_ACCESS_KEYS=<new>`, restart.

The command prints counts and row ids only, never a secret. If the key leaked, also replace the passwords themselves
on the platforms: an old database backup can still be opened with the leaked key.

## 7. Excel import

Event page → «ورود اطلاعات شخصی از اکسل» (`importer.py`, `import_template.py`; file reading is `core/spreadsheet.py`,
shared with the calendar importer).

- **Template:** per event, prefilled with its audience; student code, national code and name for reference, then link,
  username, password, access code and note. Existing secrets are never exported. Codes are Text cells, and names can't
  run as formulas.
- **Matching:** by student code or national code, with Persian digits accepted and lost leading zeros restored.
- **Errors block the whole file:** unknown student, a student outside the admin's branches, a duplicate student in the
  file, two codes pointing to different students, a bad link, an over-long value, a note alone on a new row.
- **A warning, still saved:** a student outside the audience, highlighted in the preview. Such a row does nothing unless
  the student joins the audience.
- **Skipped:** rows with no access data, so a partly filled template works.
- **Preview:** the totals; then only the rows with an error or a warning, one by one (masked); then the rows without
  errors counted per class (new and update) in a collapsed block. Valid rows are never listed one by one. The class
  comes with the branch in the same query, so the preview's query count doesn't grow with the file.
- **Re-import:** updates the student's row, and blank cells keep the stored value.
- **Preview:** masked. The session holds one encrypted token of the rows, tied to the admin and the event, expiring after
  30 minutes; it is cleared on confirmation or reload. The file isn't kept.
- **Confirmation:** validates again, locks the event row and saves everything or nothing.
- **Limits:** `ONLINE_ACCESS_IMPORT_MAX_ROWS` rows and 5 MB. No message ever repeats a link or secret.

## 8. Admin

| Who | May |
| --- | --- |
| Superuser | Everything, including «کل مدرسه» and reveal |
| Staff with the model permissions and `BranchAccess` | **See** items that touch their branches and whole-school items; **change** only items wholly inside their branches. Can't tick «کل مدرسه»; need one target in their branches; a grade needs a branch. Classes, students and exclusions must be theirs. On anything else: no access rows and no reveal |
| Staff without the permission | 403 |
| Teachers, supporters, the director, students | Nothing; no admin access. Teachers and supporters have their own pages (§11), the director counts only (`docs/apps/director.md` §3.5) |

The event and announcement lists show «ثبت‌کننده», since not every item is made by an admin.

- **Secrets:** `••••••` everywhere: lists, inlines, row pages, the import preview. A holder of
  `online_classes.view_access_secret` (granted by hand) presses «نمایش» on one row; the page only shows on POST, sends
  `no-store`, and the click goes to the admin history without the value. Without it, staff can enter or replace a secret but
  not read it; a blank field keeps the stored value. A row's student can't be changed after creation.
- **«چه کسانی می‌بینند»** (event and announcement change pages, `_audience_report.html`): one line of counts, and nothing
  per student.
  - **The line:** «N دانش‌آموز مخاطب»; for a personal event also «… با ردیف دسترسی · … بدون ردیف».
  - **Below it:** a per-class table in a `<details>` element, closed by default (no JS), with one row per class.
  - **Links:** each number opens the list page, filtered by class and/or access.
  - **Branch scope:** a non-superuser sees counts of their branches only, under «فقط دانش‌آموزان شعبه‌های شما». This
    includes whole-school items they can view but not change.
  - **Queries:** a fixed number whatever the audience size (locked in tests: event page 28, announcement page 20 since Phase 2).
- **Student list page** (`<event or announcement>/<id>/students/`, `audience_students.html`):
  - **Access:** the same as the item's page. It needs view or change permission on the model, and an item outside the
    admin's items is a 404.
  - **Rows:** names of the admin's branches only, 100 per page.
  - **Search:** first and last name, student code and national code (Persian digits work). The national code is
    searchable but never shown.
  - **Filters:** class (only the audience's classes) and, for personal events, «همه / با ردیف / فقط بدون ردیف».
  - **Without JS:** plain GET forms and links. Pages keep the filters.
  - **Access rows:** for a personal event, the column names what a row holds («لینک، رمز»), never a value. For admins
    who may change the event, it links to the row's page. A student without a row gets «افزودن ردیف» if the admin also
    has `add_onlineeventaccess`.
  - **Queries:** a fixed number (locked: 19 since Phase 2).
- **Adding one row** (`onlineeventaccess/add/?event=&student=&next=`): the access row add page exists only for a
  personal event given in `?event=` that the admin may change. Otherwise it's a 403, or a 404 for an unknown or shared
  event, and the rows list has no add button.
  - **Student:** prefilled; it must be in the event's audience and the admin's branches, without an existing row,
    whatever is posted.
  - **Return:** after saving or adding, the admin goes back to `next` only if it's a path on this site to that event's
    list page. Anything else gets Django's default redirect. «ذخیره و ادامه» stays on the row.
- **Event page:** the summary above, a blank inline row for adding by hand (existing rows are **never** listed there:
  they're edited from the list page or «دسترسی‌های شخصی»), template, import and «ساختن اطلاعیه».
- **Actions:** duplicate (a hidden copy with the audience, no rows, status back to scheduled, «(کپی)» in the title;
  a copy of a series' occurrence is a standalone event, outside the series), and
  «حذف دسترسی‌های شخصی» for ended events (asks first, needs the delete permission). An active postponed event
  hasn't ended, whatever its old time says, and neither has a series that has one. This deletes
  the rows; the retention command (§12.4) only empties them.
- **«ساختن اطلاعیه»:** the add form prefilled with title, window (now until the event ends) and audience. It's a copy: later
  changes to the event's audience don't follow.
- **Filters:** date, state (including «به‌تعویق‌افتاده، بدون زمان جدید»), type, platform, branch, grade. Branch and grade include
  whole-school items and items reaching them through a class.
- **Images:** re-encoded to JPEG through `website.images`; no SVG. Logos sit on a white tile because JPEG flattens transparency.
- **Student pickers** (`pickers.py`): «دانش‌آموزان», «دانش‌آموزان مستثنا» and an access row's student are select2
  autocomplete widgets backed by this app's own view (`…/onlineevent/student-autocomplete/`), never one checkbox per
  student. Branches, grades and classes stay checkboxes.
  - **Results:** students with a current enrolment, in the admin's branches (superuser: every branch). Searchable by
    name, student code and national code, and labelled «name · code · class · branch».
  - **Who can ask:** only this app's student fields; staff need `student.view_studentprofile` (or change).
  - **Form validation:** the form's queryset is the same set plus the students already selected on the item, so a
    forged id is "not a valid choice", and `targets_problems` checks branches again.

## 9. Settings (`base.py`)

| Setting | Default | Meaning |
| --- | --- | --- |
| `ONLINE_JOIN_LEAD_MINUTES` | 15 | Join opens this long before the start; events can override |
| `ONLINE_PAST_DAYS` | 14 | How long ended items stay in «گذشته» |
| `ONLINE_DASHBOARD_ITEMS` | 5 | Items in the dashboard's card |
| `ANNOUNCEMENT_MAX_VISIBLE` | 3 | Banners shown at once |
| `ONLINE_ACCESS_IMPORT_MAX_ROWS` | 1000 | Rows in one Excel file |
| `ONLINE_ACCESS_KEYS` | environment | See §6 |
| `ONLINE_ACCESS_RETENTION_DAYS` | 30 | Personal access data is emptied this long after the end (§12.4; read in `services.retention_cutoff`) |
| `ONLINE_NEW_DAYS` | 7 | An event never seen is «جدید» only if created within this many days (read in `changes.py`) |
| `ONLINE_BADGE_DAYS` | 7 | The sidebar badge counts events starting within this many days, plus live and postponed ones (read in `changes.py`) |
| `ONLINE_URGENT_CHANGE_HOURS` | 72 | The urgent banner offer works for events starting within this many hours (read in `changes.py`) |

## 10. Phase 2, Part A

### 10.1 Student groups (`StudentGroup`)

- Name, branch, academic year, members, description, active. Unique name per year and branch. Never deleted;
  deactivate instead.
- An audience target like a class: one more `groups` M2M on `AudienceTargets` and one more term in `audience.py`, in
  both directions. Only active groups of the current year count.
- New members must be currently enrolled in the group's branch. A member who moved since stays listed, marked
  «خارج از شعبه‌ی گروه» on the member page, and is reached only while their enrolment matches the audience's other rules.
- Admin: scoped to the admin's branches; members use the scoped student picker; the change page shows «N عضو», linking
  to a paginated member list. The groups picker on events, series and announcements is an autocomplete of usable
  groups in the admin's branches. «مخاطبان» names the groups.

### 10.2 Weekly series (`OnlineSeries`, `series.py`)

- **What it holds:** an event's details (`EventDetails`), the audience, weekdays (Thursday and Friday allowed, with a
  note), one start and end time, a date range inside one academic year, `cancel_on_unplanned`, active.
- **Concrete occurrences:** `sync_series(series)` makes real `OnlineEvent` rows (`series`, `occurrence_date`, unique
  together) for every date that hasn't ended. Every save of a series runs it; it is idempotent.
- **What a series edit changes:** future, not detached occurrences take the title, type, platform, subject, class
  subject, description, access mode, link, leads, times and audience. Status, status note and `is_active` stay the
  occurrence's own. Started occurrences never change.
- **Detached:** editing one of those fields on an occurrence by itself marks it `detached` («جدا از سری»); the series no
  longer changes it. «برگرداندن به سری» (a POST button on the occurrence page) clears the flag and re-applies the series.
- **Dates that drop out:** future, not detached occurrences are deactivated, never deleted, and come back if the date
  returns. Detached ones are kept and listed on the series page.
- **Series page:** the audience summary, a link to its occurrences, partly closed dates, unplanned closures it is held
  on, and detached occurrences whose date dropped out. Series are never deleted.
- **Command:** `sync_online_series [--series ID] [--dry-run]`, the same code; the dry run rolls back.

### 10.3 Closures

- `academic_calendar` sends `closures_synced(start, end, academic_year)` from `sync_cancelled_sessions`, inside its
  transaction, when closures may have changed (not for a timetable-only re-sync). `online_classes.signals` connects
  `series.sync_closures`; the calendar never imports this app (a test checks the source).
- **Rule:** a whole-day closure (no bell scope) that covers every class the occurrence's audience reaches cancels it:
  «تعطیل رسمی» always, «تعطیلی غیرمنتظره» only with `cancel_on_unplanned`. The status note is the closure's title and
  `closure` points at it. When no applying closure covers it any more, it is restored.
- A closure covering part of the audience leaves the occurrence scheduled and is listed on the series page with its
  type. Bell-scoped closures are ignored; Thursday and Friday have none.
- A status set by hand on an occurrence (`status_by_hand`) is never changed by a sync.

### 10.4 Changes, «جدید» and «تغییر کرد» (`changes.py`)

- `OnlineEventChange` records time (old → new), link and platform (`••••••` only), status (old → new, with the note) and
  «اطلاعات ورود» for one student. Every write path records: the event admin, series syncs («سری», no user), closure syncs
  («تقویم», no user), the inline, the row pages and the import. A series row is recorded on each future, active, not
  detached occurrence where the student has no row of their own.
- The event page lists the latest ten in a closed «تغییرات اخیر» block: one query.
- **Marks:** «جدید» for an event the student has never seen, created within `ONLINE_NEW_DAYS`; otherwise «تغییر کرد: …»
  with the kinds recorded since the last view. Never on an ended card. The flags are subqueries of the events query.
- **Seen:** `/student/online/` writes `OnlineEventSeen` for the cards it showed as new or changed, in one upsert, and
  nothing when there were none. The dashboard shows the marks but never clears them.
- **Badge:** «کلاس‌های آنلاین» in the student sidebar counts new or changed events that are live, start within
  `ONLINE_BADGE_DAYS`, or are postponed (whatever their old date). Later events still show their mark on the card. `online_classes.context_processors.unseen` is lazy: two queries, only on pages that render it.
- **Urgent banner offer:** on an event's change page, for admins with `add_announcement`, «ساختن اطلاعیه‌ی فوری برای
  مخاطبان این رویداد». Acted on only when the time, link or status changed and the event starts within
  `ONLINE_URGENT_CHANGE_HOURS` and hasn't ended; otherwise a message says why. The banner is urgent, linked to the event,
  has its audience (groups included), runs from now to the event's end, and names what changed, never a link or secret.

### 10.5 «ورود» and the open report

- Cards link to `/student/online/<id>/join/`, never to the outside link, so a personal link never appears in our pages,
  URLs or logs. The view applies the card's own rules:
  - outside the audience, inactive, or without a current enrolment: 404;
  - otherwise, when there is no way in right now, back to `/student/online/` with one of: «زمان ورود به این کلاس هنوز
    نرسیده است.», «این کلاس تمام شده است.», «این کلاس لغو شده است.», «این کلاس به تعویق افتاده است؛ زمان جدید اعلام
    می‌شود.», «لینک شما هنوز ثبت نشده؛ با مدرسه تماس بگیرید.», «این برنامه لینک ورود ندارد.» («کلاس» follows the event
    type: آزمون، جلسه، برنامه);
  - otherwise a redirect to the link, and `OnlineEventOpen` counts it (`get_or_create`, then `F()`).
  - Headers: `Cache-Control: no-store`, `Referrer-Policy: no-referrer`. `?test=1` («آزمایش ورود») follows the credentials
    window and is never counted. Nothing is counted on a refusal.
- **Report:** on the event's summary and list page, «باز کرده · باز نکرده», a filter and «خروجی اکسل» of the current
  filters (names, codes, class, first and last open, count; text cells only), with «باز کردن لینک به معنی حضور در کلاس
  نیست». Superusers, and staff with `online_classes.view_open_report` (granted by hand), within their branches.

### 10.6 Acknowledgements

- `Announcement.requires_ack` («نیاز به «متوجه شدم»») and `AnnouncementAck`. The banner shows «متوجه شدم», a plain POST
  form; until pressed it can't be closed. Pressing it also closes a banner that may be closed; an urgent one stays,
  showing «تأیید شد».
- The report is the same as opens: «تأیید کرده · تأیید نکرده», the filter and Excel, under `view_open_report`.

### 10.7 Series-level access rows

- `OnlineEventAccess` has `event` or `series`, exactly one (a check constraint), unique per owner and student.
- On an occurrence the student's own row wins, as a whole row; otherwise the series row. The student page still reads
  rows in one query.
- The series page has the same summary, list page («افزودن ردیف» with `?series=…&next=…`), Excel template and import,
  reveal and re-encryption. A series row edited from an occurrence's list returns there.
- «حذف اطلاعات ورود سری‌های پایان‌یافته» (series list action) deletes a series' rows once its last occurrence has ended;
  occurrences' own rows stay with them.

## 11. Phase 2, Part B: the panels (ADR-029)

Teachers and supporters schedule for their own classes at `/online/manage/` (namespace `online_manage`,
`manage_urls.py`), each inside their own panel's shell. No migration, no new permission and no new setting.

### 11.1 Scope and ownership (`permissions.py`)

`PanelScope` is built once per request and passed to the forms, the student list and the reports.

| | Teacher | Supporter |
| --- | --- | --- |
| Classes | Active classes of the current year where they have an active class subject, while their assignment is active | `SupervisorScope` classes that are active and of the current year |
| Can make | Events | Events and announcements |
| `is_superuser`, staff, any permission | Changes nothing | Changes nothing |

- **`own_items`, what they may change:** made by them, not an occurrence of a series, for classes only, all of them in
  the scope, and (announcements) not «فوری». Anything else is a 404. Exclusions don't matter.
- **An item that left the scope** (a class taken away, an audience widened by an admin) stays in their list by title
  only, with «خارج از کلاس‌های فعلی شما؛ برای تغییر با مدرسه هماهنگ کنید» and no link.
- **`reported_items`, what they may see a report on:** §11.5.

### 11.2 URLs (`manage_views.py`)

All `never_cache`. «A» also exists as `announcements/…`, which is a 404 for a teacher.

| URL | Methods | Content |
| --- | --- | --- |
| `events/`, `events/add/`, `events/<id>/` (A) | GET, POST | Their own items, newest first; the form |
| `events/<id>/students/` (A) | GET | The student list, the open or acknowledgement report, `?export=xlsx` |
| `events/<id>/students/exclude/` (A) | POST | «نشان نده» / «برگرداندن» |
| `events/<id>/access/add/`, `…/access/<row>/` | GET, POST | One student's personal row |
| `events/<id>/access/template/`, `…/access/import/` | GET; GET, POST | The Excel template and import |
| `events/<id>/links/`, `…/links/<link>/` | GET, POST | Recordings and «کارنامه» of a held event (§12.3) |
| `events/<id>/links/<link>/delete/` | POST | Deletes one |
| `reports/`, `reports/event/<id>/`, `reports/announcement/<id>/` | GET | «گزارش کلاس‌های من» |

The forms (`manage_forms.py`) are the admin's forms with fewer fields; a field that isn't in `Meta.fields` can't be
posted. Left out: every target except classes, series, the urgent-banner offer, images, priority, pin and the level
«فوری». A teacher may choose one of their own lessons («درس»), whose class must be among the chosen classes.

### 11.3 Student list and exclusions

- `reports.StudentList` is the admin's list limited by `class_ids`. The panels never show, search or export a national
  code.
- «نشان نده» takes a student of the audience. «برگرداندن» lists only excluded students **currently enrolled in the
  item's classes**. Anyone else (excluded by an admin, or moved to another class since) is never named, and posting
  their id is a 404.

### 11.4 Personal rows

- A row is reached only through the author's own personal event, and only while its student is in the audience.
- **Nothing stored is ever shown**, whatever permissions the author has: the pages name the stored fields («لینک، رمز»),
  a blank field keeps its value, and there is no reveal page. The username isn't a secret and is shown in its field.
- The import is the admin's (`importer.handle(..., audience_only=True)`), with the same encrypted preview. A code
  outside the audience is an error with the same words as an unknown code and no name. The template leaves the national
  code column empty; a file may still use it.

### 11.5 «گزارش کلاس‌های من»

Read-only reports on **every active item that reaches their classes**, whoever made it: any kind of audience, series
occurrences included.

- **Which items:** a supporter sees all such events, and announcements that ask for «متوجه شدم». A teacher sees events
  only: one with a subject (its own, or its class subject's) only in classes where they teach that subject; one without
  a subject in all their classes.
- **Time range:** events are on the student page's tabs (`OnlineEventQuerySet.in_tab`, `?tab=`): `today` (default, also
  for an unknown value) and `upcoming`, nearest first, and `past` (`ONLINE_PAST_DAYS`), newest first. The tab is kept in
  the page links, and through a report back to the list. Announcements have no tabs, and an event's own report page has
  no time limit.
- **What:** the list, counts, names and Excel of the students of their own classes. No edit, exclusion, access rows (not
  even how many are missing), join link or secret.
- `PanelScope.report_class_ids(item)` gives the classes shown, and `reported_items` is the same rule as one query.

## 12. Phase 3, Part A: recordings, «کارنامه», the archive and retention (ADR-030)

### 12.1 Links (`models/link.py`)

- `OnlineEventLink`: kind (ضبط / کارنامه), title, link, «قابل دیدن تا» (recordings only), who and when. At most one
  «کارنامه» per event, by a constraint.
- Its own table, so a series sync, «کپی», the detach rule and the change log never touch a link, and adding one never
  detaches an occurrence.
- **Only a held event takes one:** «طبق برنامه» and ended (`OnlineEvent.takes_links_at`). If the event is later cancelled,
  postponed, deactivated or moved to the future, its links stay stored and students don't see them.
- **Link rule:** `validate_https_url` with any domain; the platform's list isn't used, since recordings are often elsewhere.
- **«کارنامه» is one link for the whole audience.** Every form warns not to link a file with other students' grades. There
  are no per-student results.
- **«قابل دیدن تا»** includes that whole day in Tehran. It closes the school's own URL only: a family that already has the
  outside address may still open it.
- **Admin:** rows on the event's page, for whoever may change the event; no permission of their own.

### 12.2 For students (`selectors.py`)

- **«گذشته» and «آرشیو»** show each held event's links. The outside address is in no page: a link leads to
  `/student/online/links/<id>/`, which redirects with the headers of «ورود».
- **Who:** the event's audience rule, with the student's **current** class. A student who changed class sees the new
  class's archive for the whole year and no longer the old one's.
- **How far back:** `archive_start`: the start of the student's current academic year, or `ONLINE_PAST_DAYS` ago if that is
  earlier. The audience rule has no year, so without this last year's event for a grade would open for this year's
  students. The page and the link URL both use it. When a new year becomes current, the old archive closes.
- **An expired recording** isn't listed, and its URL goes back to the archive with «مهلت دیدن این ضبط تمام شده است».
  Anything outside the rules above is a 404.
- **The archive page:** filters by subject, month and «فقط با ضبط یا کارنامه»; 20 per page; five queries of its own at most
  (17 in all, locked in `test_archive.py`). It reads no access row and clears no «جدید» mark.
- **Opening a recording isn't recorded.**

### 12.3 Who may add them in the panels (`permissions.link_rights`)

| Who | May |
| --- | --- |
| Whoever may change the event (`own_items`) | Add, change and delete all its links |
| A teacher who didn't make it | Add links, and change or delete their own, if the event has a subject and **every** class it reaches is one where they teach that subject |
| A teacher of that subject when it reaches other classes, or an event without a subject | Nothing; the report page says why in one sentence and tells them to ask the school |
| Anyone else, including a supporter on an event they didn't make | 404 |

- "Every class it reaches" is asked on each request, from the current students (`audience.reaches_beyond_classes`).
- A teacher finds a weekly session through the reports' «گذشته» tab, so for `ONLINE_PAST_DAYS`. After that an admin adds it.
- Another person's link is listed by title and kind only.

### 12.4 Clearing personal data (`clear_online_access`)

`ONLINE_ACCESS_RETENTION_DAYS` (30) after an event has ended, its personal rows are emptied: link, username, password,
code **and note**. The row stays with `cleared_at`, so the school can still answer "did my child have a password for that
exam?". A check constraint allows a row either with a way in or cleared and completely empty.

**When something has ended**

| | Ended |
| --- | --- |
| Event, also cancelled or inactive | When its end time has passed |
| **Active postponed** event | Never, until it gets a new date. The command lists it, so a forgotten one is noticed |
| Series' own rows | After its last date and its last occurrence (`series.has_ended`), none of them postponed |
| An occurrence's own rows | With that occurrence |

**What a cleared row means.** For the student's card, «لینک شما هنوز ثبت نشده», the forms, the import and the change log it
is no row. In the reports of an event that is over it counts as a row and shows «داشت؛ در … پاک شد». Entering new data makes
it an ordinary row again. An event's shared link, the opens and the change log are not touched, and students see no
«تغییر کرد».

**Running it**

```bash
docker compose exec web python manage.py clear_online_access            # dry run: ids, end dates and counts
docker compose exec web python manage.py clear_online_access --apply    # clears; can't be undone
```

Nothing runs it on its own. From the server's cron, for example every night at 03:30 (the path is the project's folder;
`-T` because cron has no terminal):

```cron
30 3 * * * cd /path/to/project && docker compose exec -T web python manage.py clear_online_access --apply >> /var/log/clear_online_access.log 2>&1
```

It never prints a name or a value. A second run clears nothing more. Each event or series is locked and checked again just
before it is cleared.

**What it doesn't reach**

- **Database backups made earlier still hold the old data.** Delete old backups on the school's own schedule.
- An Excel preview nobody confirmed stays in the session table, encrypted, and the page refuses it after 30 minutes.
  `python manage.py clearsessions` removes expired sessions.
- The filled Excel files on staff computers.

## 13. Phase 3, Part B: the calendar (`selectors.calendar_page`)

`/student/online/calendar/?month=1405-08`: plain GET, no JS, `never_cache`. No migration, setting or permission.

- **Which events:** `calendar_events`, made of the tabs' and the archive's own query methods, the audience rule and
  `archive_start`. A test compares the calendar's events with those of the three tabs and the archive.
- **Which months:** from the month of `archive_start` to the end of the student's academic year, or this month if that is
  later. Any other value is a 404.
- **Which day:** the day an event starts, in Tehran. An end on a later day is written with its date.
- **What an entry shows:** title, time, status and the marks. The link, description and access rows aren't read at all.
  Marks are shown, but only the student page clears them.
- **Postponed events** have no date; they are listed under every month.
- **Where an entry leads:** `#event-<id>`, on the tab it is on now (`OnlineEventQuerySet.with_tab`, the rule of `in_tab`),
  or in the archive filtered by that month, on the page that has it (`_archive_pages`). **If the archive's order, page
  size or month filter changes, `_archive_pages` must change with it;** a test opens every link.
- **«اطلاعیه دارد»** appears only for a banner the dashboard shows this student now (`banners`, its limit included), and
  leads there.
- **Closures:** `Closures` for the student's own class, with the type in words. Some bells only: «بخشی از روز تعطیل است»
  (`Closures.partial_event_for`). A Thursday or Friday never shows one.
- **Still on, on a day closed all day:** «مدرسه تعطیل است؛ این کلاس آنلاین برگزار می‌شود»; once it is over, «مدرسه تعطیل بود؛ …
  برگزار شد». An event without a link («فقط اطلاع‌رسانی») isn't online, so it says «… لغو نشده است».
- **Queries:** 19 at most for the whole page, 16 when the month has no closure (locked in `test_calendar.py`).
- **Layout:** one list of days. From 1100 px a seven-column month from Saturday; below that an agenda without the empty days.
