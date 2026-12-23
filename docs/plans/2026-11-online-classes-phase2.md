# Report: online classes Phase 2, Part A (groups, weekly series, changes, opens, acknowledgements)

**Status:** committed on `feature/online-phase2-a` (from `main` at `c3ede08`) in five commits, one per step (see the
plan's §5). **Merged into `main` and pushed on 2026-12-23, not deployed.** Part B (§6) has its
own report, `docs/plans/2026-12-online-classes-phase2-b.md`.
Three follow-up fixes (`fix/online-phase2-followups`: duplicating an occurrence, the badge's 7 days, the blog sitemap
test) were reviewed, **merged into `main` and pushed on 2026-12-23, not deployed**; no migration. Plan:
`docs/plans/2026-11-online-classes-phase2-plan.md` (approved 2026-11-17 with D3 extended and D4, D12 and D13 changed).

## 1. Summary and reasoning

Part A gives the admin five things on top of Phase 1:

1. **Student groups** (§2): a named list of students of one branch and year, used as an audience like a class. It is
   one more M2M on `AudienceTargets` and one more term in `audience.py`, as ADR-027 anticipated.
2. **Weekly series** (§1): `OnlineSeries` generates real `OnlineEvent` occurrences. A series edit updates future
   occurrences nobody edited on their own; the school calendar's closures cancel and restore them through a signal
   the calendar sends; personal login details can belong to the series and serve every occurrence.
3. **Changes students notice** (§3): a change log written by every write path, «جدید» / «تغییر کرد» on cards, a
   sidebar badge, and an urgent banner offer on the event form.
4. **Opens** (§4): «ورود» goes through `/student/online/<id>/join/`, which applies the card's rules and counts opens;
   the admin's summary and list page report them, with Excel.
5. **Acknowledgements** (§5): an announcement can ask for «متوجه شدم», reported the same way.

**Rejected alternatives** (details in ADR-028 and the plan's §1):

- *Occurrences computed on the fly* instead of rows: every reader, per-date edits and access rows would need the rule.
- *A separate table for series access rows*: two code paths for the import, the student page and re-encryption.
- *`academic_calendar` calling `online_classes`*: the calendar would depend on online classes; a signal keeps the
  dependency one way.
- *Marking cards seen on the dashboard too*: a parent tapping through from the dashboard would lose the marks.
- *Showing the outside link on the card next to the counted one*: it would let opens go uncounted and put personal
  links back into our HTML.

## 2. Files changed / added

### Models and migrations

| File | Change |
| --- | --- |
| `online_classes/models/details.py` | New abstract `EventDetails`: the fields an event and a series share, their rules (`details_errors`), `kind_noun` |
| `online_classes/models/event.py` | On `EventDetails`; `series`, `occurrence_date`, `detached`, `status_by_hand`, `closure`; occurrence constraint |
| `online_classes/models/series.py` | New `OnlineSeries` |
| `online_classes/models/group.py` | New `StudentGroup` |
| `online_classes/models/audience.py` | `groups` M2M |
| `online_classes/models/access.py` | `series` owner, nullable `event`, owner constraints, `AccessQuerySet` (`of`, `applying_to`, `own_first`) |
| `online_classes/models/change.py` | New `OnlineEventChange`, `OnlineEventSeen` |
| `online_classes/models/open.py` | New `OnlineEventOpen`, permission `view_open_report` |
| `online_classes/models/announcement.py` | `requires_ack`, `AnnouncementAck`, `with_ack_of`, ack-aware `in_order` |
| `online_classes/migrations/0003`–`0008` | `student_groups`, `series`, `series_access_rows`, `change_log`, `opens`, `acknowledgements` |

### Services, selectors and views

| File | Change |
| --- | --- |
| `online_classes/series.py` | New: `sync_series`, `reattach`, `has_ended`, `evaluate`, `apply_closures`, `sync_closures`, `future_report` |
| `online_classes/changes.py` | New: `snapshot`, `record`, `record_access(_many)`, `recent`, `marks`, `is_new`, `mark_seen`, `urgent_refusal`, `urgent_banner`; reads both new settings |
| `online_classes/audience.py` | Groups term in every function; `tracked` counts and annotations; series rows count on occurrences |
| `online_classes/selectors.py` | Series rows on cards (one query), marks, `unseen_count`, `join_target`, banner ack state |
| `online_classes/services.py` | Owner-aware import save and row recording, `clear_series_access_rows`, `record_open`, `mark_seen`, `acknowledge` |
| `online_classes/importer.py`, `import_template.py` | Owner-aware seal and existing rows; `write_text_cell` shared with the export |
| `online_classes/views.py`, `urls.py` | `join`, `acknowledge_announcement`; the online page marks cards seen; dismiss waits for the ack |
| `online_classes/context_processors.py` | New lazy `unseen` |
| `online_classes/signals.py` | Connects `closures_synced` |
| `online_classes/management/commands/sync_online_series.py` | New command |
| `academic_calendar/signals.py`, `services.py` | `closures_synced` signal, sent from `sync_cancelled_sessions`; nothing else changed there |

### Admin, forms, templates, static

| File | Change |
| --- | --- |
| `online_classes/admin.py` | `StudentGroupAdmin` and member page; `OnlineSeriesAdmin`; `AccessImportMixin` shared by events and series; occurrence detach / `status_by_hand`, «برگرداندن به سری»; change log and urgent offer; owner-aware access admin; `Tracking` reports with Excel |
| `online_classes/forms.py` | Group and series forms, groups in the audience, the urgent checkbox, `changes_way_in` |
| `online_classes/pickers.py` | Group members use the scoped student picker |
| `templates/admin/online_classes/…` | Group change form and members page, series change form, event page (reattach, recent changes), summary and list page (tracking), import page (owner-aware) |
| `templates/online_classes/_event_card.html`, `_announcements.html` | Join links, marks, «متوجه شدم» / «تأیید شد» |
| `static/online_classes/css/online.css` | Marks and ack styles |
| `template/partials/sidebar.html` | The badge on «کلاس‌های آنلاین» (student branch only) |
| `teachlog/config/settings/base.py` | `ONLINE_NEW_DAYS`, `ONLINE_URGENT_CHANGE_HOURS`, the context processor |

### Tests and docs

| File | Change |
| --- | --- |
| `online_classes/tests/test_groups.py`, `test_series.py`, `test_series_closures.py`, `test_series_access.py`, `test_changes.py`, `test_join.py`, `test_acks.py` | New (130 tests) |
| `online_classes/tests/test_student_pages.py`, `test_links.py`, `test_audience_admin.py` | Join links instead of outside links; locked counts with the reason |
| `online_classes/testing.py` | `make_series`, `make_group`; `make_access` takes a series |
| `docs/apps/online_classes.md`, `docs/apps/academic_calendar.md`, `docs/database.md`, `docs/database-mermaid.md`, `docs/architecture-decisions.md` (ADR-028), `docs/changelog.md`, the plan's §5 | Updated |

## 3. Models and migrations

| Migration | Database effect |
| --- | --- |
| `0003_student_groups` | Creates `online_classes_studentgroup` and its members table; adds the `groups` through tables of events and announcements |
| `0004_series` | Creates `online_classes_onlineseries` and its six target tables; adds five nullable or defaulted columns to `online_classes_onlineevent` and the conditional unique occurrence constraint |
| `0005_series_access_rows` | `onlineeventaccess.event` becomes nullable; adds `series`; replaces the unique constraint with two conditional ones and adds the one-owner check |
| `0006_change_log` | Creates `onlineeventchange` (with an index) and `onlineeventseen` |
| `0007_opens` | Creates `onlineeventopen`; adds the `view_open_report` permission |
| `0008_acknowledgements` | Adds `announcement.requires_ack` (default false); creates `announcementack` |

Schema only: no migration writes or converts a row. Existing access rows keep their `event` and satisfy the new
constraints as they are.

**Verified:** `makemigrations --check` reports no changes; on a scratch SQLite copy the app migrated forwards, back to
0002 and forwards again cleanly; the PostgreSQL test database is built from them on every full run. The local Docker
database was **not** migrated.

**Rollback:** `migrate online_classes 0002` reverses all six. Reversing 0005 requires deleting series-level access rows
first (an `event` becomes required again); reversing 0004 requires no occurrences with a `series` (the `PROTECT`
foreign key goes with the column). Take a backup before migrating on the server, as always.

## 4. URLs, views and permissions

| URL | Who | Otherwise |
| --- | --- | --- |
| `/student/online/<id>/join/` | A student with a current enrolment in the event's audience | 404 outside the audience, for an inactive event or without an enrolment; a non-student is sent away by `student_required` |
| `POST /student/announcements/<id>/ack/` | A student in the banner's audience, inside its window, on a banner with `requires_ack` | 404; GET is 405 |
| `POST /student/announcements/<id>/dismiss/` | As before | Now also 403 while «متوجه شدم» hasn't been pressed |
| Admin: groups, series | Superuser; staff with the model permissions and branch access, scoped like events | 403 / 404 outside the branches; delete is never offered |
| Admin: `onlineevent/<id>/reattach/` | POST, change permission on the occurrence | 405 for GET; 403 / 404 |
| Admin: `onlineseries/<id>/access-import/…` | Change permission on a personal series and `add_onlineeventaccess` | 403; 404 for a shared series |
| Admin: `onlineeventaccess/add/?series=…` | As for `?event=`: change permission on the personal series | 403 / 404 |
| Opens and acknowledgement reports (summary, list page, `?export=xlsx`) | Superuser, or staff with `online_classes.view_open_report`, within their branches | Not shown; the export returns the plain list page |
| Urgent banner checkbox | Admins with `add_announcement`, on an event's change page | Not shown, and a forged POST is ignored |

Teachers, supporters and the director still have no access to any of this (Part B).

## 5. Settings

| Setting | Default | Read in | Meaning |
| --- | --- | --- | --- |
| `ONLINE_NEW_DAYS` | 7 | `online_classes/changes.py` | An event never seen is «جدید» only if created within this many days |
| `ONLINE_URGENT_CHANGE_HOURS` | 72 | `online_classes/changes.py` | The urgent banner offer works for events starting within this many hours |

Change them in `teachlog/config/settings/base.py`; nothing else reads them.

## 6. Decisions

Approved D-items: D1–D15 as in the plan's §1, with the changes made at approval (D3's change-log addition, D4 by
closure type with `cancel_on_unplanned`, D12 with 72 hours, D13's redirect with a message). Resolved during
implementation, the option most consistent with the existing code:

1. **`EventDetails`.** The shared fields of an event and a series moved into an abstract base; the migration produced
   no `AlterField`, so the event table didn't change.
2. **Which edits detach an occurrence.** Any of the series' fields, the times or the audience. A status or note edit
   doesn't detach; it sets `status_by_hand` and clears `closure`.
3. **Restoring.** A closure's cancellation is undone when no applying closure covers the date any more and the status
   wasn't set by hand; `closure` is cleared and the note emptied.
4. **New occurrences aren't "changes".** Only writes to an existing occurrence are logged; a new date is «جدید».
5. **New personal rows count as «اطلاعات ورود».** A row appearing is what the family needs to notice; a note-only
   edit is not a change.
6. **The badge** counts today's and upcoming events (`current_or_coming`), including a postponed one, and ignores ended
   ones, the same set the marks appear on. *Changed on 2026-12-23 after the merge: only live events, those starting
   within `ONLINE_BADGE_DAYS` (7) and postponed ones (branch `fix/online-phase2-followups`).*
7. **The join view's order of reasons:** cancelled, postponed, ended, info only, personal without a row, unreadable
   row, then "not open yet". A personal row with no link anywhere gets «این برنامه لینک ورود ندارد.».
8. **The urgent offer** also needs the event not to have ended; its banner runs at least one minute.
9. **Series clear action.** «حذف اطلاعات ورود سری‌های پایان‌یافته» on the series list, under the same delete permission
   and confirmation as events' clear action.
10. **Reports on events only.** Opens are per occurrence; a series page shows no open counts.
11. **`kind_noun`** («کلاس», «آزمون», «جلسه», «برنامه» for «سایر») is shared by the join messages and the urgent banner.

## 7. Tests

**New:** 130 tests in seven files:

- **Groups (24):** the audience term both ways; branch rules and forged ids; form scoping; autocomplete; the audience
  column; the group admin and the member page; page size and queries with 3 and 48 students.
- **Series (23):** generation and idempotence; started, detached and past occurrences; dropped dates; audience copy;
  reattach; the rules (weekdays, times, range, academic year, Thursday and Friday); the admin (add, weekend note, branch
  rules, no delete, detach, status by hand, reattach POST only and its permission); the command with and without
  `--dry-run`.
- **Closures (17):** official cancels and restores; unplanned only with the option, and the option turned on later; a
  type change both ways; an edited range; an imported closure; partial closures for both types; another branch; bell
  scope; status by hand; Thursday and Friday; started occurrences; `sync_calendar_sessions` and its dry run; the series
  command; the signal is not sent for a timetable re-sync; `academic_calendar` never imports `online_classes`.
- **Series rows (19):** constraints; the own-row-over-series-row rule as a whole row; one query on the student page;
  counts; the series page links; add with `next` and the return; a series row edited from an occurrence's list; branch
  scope; shared series take no rows; clear waits for the last occurrence; template and import; a sealed preview can't
  cross owners; re-encryption.
- **Changes (25):** each kind with masking and values; other edits record nothing; personal rows for their student; the
  event page's fixed cost; series and calendar sources; a series row recorded where it is used; the import's fixed
  queries; a dry run records nothing; «جدید» until seen; the `ONLINE_NEW_DAYS` boundary and setting; changes since the
  last view; another student's row; the dashboard never clears; ended cards; one write per page and none after; the
  badge's count, two queries and laziness; the urgent offer inside and outside the window, without a change, without the
  permission and with the setting moved.
- **Join and opens (13):** redirect, headers and counting; no personal link in the page, our URL or any log record; 404s;
  every refusal message and the type word; the test link; non-students; the report's counts, filter, Excel (filters kept,
  names never formulas), permission and branch scope; no report for info-only events.
- **Acknowledgements (9):** can't close before acknowledging; ack closes a dismissible banner and is idempotent; urgent
  stays with «تأیید شد»; partial POST, GET, no `requires_ack`, outside the audience; ordering under the cap; one query;
  the report, its permission and branch scope.

**Changed:** link assertions now check the join URL and follow it (`test_student_pages`, `test_links`); locked
counts updated with the reason: student page 13 → 15 (the badge), event page 27 → 28 (recent changes), and a page
that shows new cards writes once.

**Runs:**

| Run | Result |
| --- | --- |
| `main` at `f870e93`, before starting (2026-11-17) | PostgreSQL 1349 OK; SQLite 1349 OK, 1 skipped |
| Resume state (groups half-written, before any commit) | PostgreSQL 1349 OK |
| `online_classes` + `student` + `academic_calendar`, SQLite, after §5 | 495 OK |
| Full suite on `feature/online-phase2-a` at `9cf2039`, PostgreSQL (2026-12-23, 00:30–00:50 Tehran) | 1479 run, **1 failure**: `blog.tests.test_seo.SitemapTests.test_lastmod_follows_the_text`, not caused by this branch (below) |
| Full suite on `feature/online-phase2-a` at `9cf2039`, SQLite (2026-12-23, 00:52–01:12 Tehran) | 1479 run, 1 skipped, **1 failure**: the same blog sitemap test |
| Full suite on `fix/online-phase2-followups` at `2509cb4`, PostgreSQL (2026-12-23, 01:35–01:49 Tehran; three groups of apps side by side, each with its own test database) | 1484 OK (701 + 473 + 310) |

**The blog failure is not from this branch.** The branch changes nothing in `blog`. The test publishes a post "3 days
ago" by the real clock (it doesn't mock `timezone.now`) and expects the sitemap's `<lastmod>` to equal
`published_dt.date()`. Between 00:00 and 03:30 Tehran time the UTC date and the Tehran date differ, so the two disagree
by a day. The same test fails on `main` (`c3ede08`) when run at 00:51 Tehran. It passed in every earlier full run,
all taken in daytime. The fix belongs to the blog (mock the clock, or compare the date in the zone the sitemap
uses) and is left out of Phase 2, which adds nothing outside its scope.

**Browser check** (headless Chrome at 1280 and 375 px, on a scratch SQLite copy seeded with a series, a live exam,
two acknowledgement banners and a group; never the Docker database): `/student/online/` (today, upcoming), the
dashboard, the series add and change pages, an event and an occurrence page, both student list pages, an
announcement and a group page. No page scrolls sideways at 375 px (document and `.app-shell`). The «تغییر کرد:
لینک، وضعیت» mark, «متوجه شدم» on both banners, the series page's summary, occurrences link and import buttons render
in each panel's existing style. The server logged no errors.

## 8. Discrepancies between docs and code

- `CalendarEvent.event_type` defaults to «تعطیل رسمی» in the model, but `academic_calendar.services.create_closure`
  defaults to «تعطیلی غیرمنتظره» when no type is given. Since Phase 2 the type decides whether online occurrences are
  cancelled. Left as it is; worth checking which callers rely on the default.
- ADR-027's "direct links, no open tracking" is superseded by ADR-028; the ADR now says so.
- `docs/apps/online_classes.md` described Phase 1 only ("no tracking", "Later phases"); updated.

## 9. Open questions and deploy notes

**Merge:** done on 2026-12-23 at the user's request, after they reported the PostgreSQL tests finished. The last run
recorded here (§7) had one failure, the blog sitemap test, which fails on `main` too between 00:00 and 03:30 Tehran.
That test was fixed on `fix/online-phase2-followups`, merged on 2026-12-23 after the full suite passed on PostgreSQL (1484 OK).

**At deploy** (everything on `main` up to `f870e93` is already on the server, so only these are pending):

1. Back up the database.
2. Rebuild the image, then `docker compose exec web python manage.py migrate` (`online_classes` 0003–0008) and
   `collectstatic` (`online.css` changed).
3. Optionally `python manage.py sync_online_series --dry-run` (there are no series yet, so it reports zeros).
4. In the admin, grant `online_classes | باز کردن لینک | می‌تواند گزارش باز کردن لینک‌ها و تأیید اطلاعیه‌ها را ببیند`
   by hand to whoever should see the reports.
5. **Brief the admins:** series edits change only future, untouched occurrences; editing one occurrence detaches it;
   official holidays cancel automatically, unplanned closures only with the series option; opening a link is not
   attendance.
6. **Brief families:** «ورود» now opens the class through the school's site; «جدید» / «تغییر کرد» marks; «متوجه شدم».

**To check by hand:** the series page after a save (messages and the dates report); the event page's «تغییرات اخیر»
and urgent checkbox; the student page's marks and badge at 375 px; the join messages; the list page's Excel export in
Excel itself.
