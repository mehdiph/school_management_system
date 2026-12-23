# Report: online classes Phase 3, Part A (recordings, «کارنامه», the archive, retention)

**Status:** built on `feature/online-phase3-a` (from `main` at `6061e67`), reviewed and approved, **merged into `main`
(`--no-ff`, `2ddc9aa`) and pushed on 2026-12-23. Not deployed by this work;** see §9 for the deploy order. Plan:
`docs/plans/2026-12-online-classes-phase3-plan.md` (approved 2026-12-23, D1–D14 with two clarifications).

## 1. Summary and reasoning

- **A bug fixed first, on its own (`a463158`):** an active postponed event no longer counts as ended. «حذف دسترسی‌های
  شخصی» used to delete its passwords before it was held.
- **Recordings and one «کارنامه» link** on a held event, from the admin and both panels.
- **Students** see them on «گذشته» and on a new «آرشیو» page for the current academic year.
- **`clear_online_access`** empties personal access data 30 days after the end. A dry run unless `--apply`.

Links have a table of their own, so no sync, copy, detach rule or change log can touch one. A cleared row is kept, empty, so
the school can still say that a student had a password.

**Rejected alternatives** (ADR-030): links limited to some of an event's classes; remembering a student's past classes;
counting who opened a recording; deleting the rows instead of emptying them.

## 2. Files changed / added

| Area | Files (under `online_classes/` unless a path is given) |
| --- | --- |
| Models | New `models/link.py`; `models/access.py` (`cleared_at`), `models/event.py` (`has_ended_at`, `takes_links_at`, `not_ended`, `ended_since`) |
| Rules | `services.py` (`save_link`, `clear_access`, `retention_cutoff`), `series.py` (`has_ended`), `audience.py` (`reaches_beyond_classes`, which rows a report counts), `permissions.py` (`link_rights`) |
| Student | `selectors.py`, `views.py`, `urls.py`; templates `archive.html`, `_tabs.html`, `_event_card.html`; `css/online.css` |
| Panels | `manage_views.py`, `manage_forms.py`, `manage_urls.py`; templates `manage/links.html`, `report.html`, `edit.html`; `css/manage.css` |
| Admin | `admin.py` (link rows on the event page, «پاک‌شده در»), `forms.py`, the reveal and the delete-confirmation pages |
| Cleared rows | `importer.py`, `changes.py`, `reports.py`, `forms.py`, `manage_forms.py` |
| Command, setting | New `management/commands/clear_online_access.py`; `teachlog/config/settings/base.py` |
| Docs | `docs/apps/online_classes.md` §12, `student.md`, `database.md`, `database-mermaid.md`, ADR-030, `changelog.md`, `CLAUDE.md` |

## 3. Models and migrations

| Migration | Database effect |
| --- | --- |
| `0009_event_links` | Creates `online_classes_onlineeventlink` |
| `0010_access_cleared_at` | Adds the nullable `cleared_at`; replaces the constraint `online_access_has_a_way_in`. Changes no row |

**Checked in a throwaway PostgreSQL 16 container**, removed afterwards; the project's own containers weren't touched:

- Forwards, backwards to 0008 and forwards again, with rows in the tables: about 2 seconds.
- `clear_online_access`, then the Phase 2 code (`d223e4f`) on the new tables: it adds events and rows and opens the student
  and admin pages. **So a rollback needs only the old code, not a database change.** A cleared row looks like an empty
  row there.
- Reversing 0010 while cleared rows exist is refused by the database, and nothing changes. After deleting those rows it
  works.

`makemigrations --check` reports no changes. **Cleared data can't be brought back**, except from a backup.

## 4. URLs, views and permission rules

| URL | Who | Otherwise |
| --- | --- | --- |
| `/student/online/archive/` | Student | Other roles are redirected |
| `/student/online/links/<id>/` | A student of the event's audience, in the archive's range, while the event is held | 404; an expired recording goes back to the archive with the reason |
| `/online/manage/events/<id>/links/`, `…/<link>/`, `…/<link>/delete/` (POST) | Whoever may change the event: all links. A teacher of its subject in every class it reaches: adds, and changes their own | 404 |
| Link rows on the event's admin page | Whoever may change the event there | Not shown |

A teacher who may not add a link reads why on the event's report page (clarification 2): «این رویداد درس مشخصی ندارد؛ …» or «این
رویداد به کلاس‌های دیگری هم می‌رسد؛ …», each ending «برای گذاشتن ضبط یا کارنامه با مدرسه تماس بگیرید.» It appears only once the
event was held.

## 5. Settings

`ONLINE_ACCESS_RETENTION_DAYS = 30` in `base.py`, read only in `services.retention_cutoff`. A negative value stops the
command. `ONLINE_PAST_DAYS` also bounds the archive in the first two weeks of a year.

## 6. Decisions taken

D1–D10 as approved, with both clarifications: cancelled and inactive events are cleared too, and only an active postponed
one waits (D7); the sentence for teachers (D3). Settled while building:

- **The retention limit is to the second:** an event that ended exactly 30 days ago is cleared.
- **A series with no session at all** counts as ended after its «تا تاریخ», not at once as before.
- **An occurrence's own cleared row gives way to the series' row** if that session is held again.
- **An archive filter with an unknown value is ignored**, not a 404.
- **Supporters** get no sentence on others' events, as D3 says "nothing".
- **Replacing a «کارنامه» in the admin** is done by changing its link. Deleting it and adding another in one save is refused
  with a message.

## 7. Tests

79 new tests: links and the admin (17), the archive and the links' URLs (20), the panels (17), ended and retention (25). The
panels' access matrix walks the new pages too.

| Run | Result |
| --- | --- |
| Affected apps after each step, SQLite | OK before every commit |
| Full suite at `4504020`, PostgreSQL (six parts side by side, each with its own test database) | **1664 OK** (753 + 592 + 49 + 118 + 102 + 50) in 9 minutes; 1585 on `main`, plus the 79 new |
| Full suite at `210b203`, PostgreSQL (run by the reviewer; the merge has the same files) | 1664 OK |

Only documents changed between the two runs.

**What they hold:** the audience and year rules of the archive and of each link's URL; the last day at midnight in Tehran;
a student who changed class; that no page contains an outside address; every D3 role and forged ids; that a link never
detaches an occurrence and survives a sync; the retention limit, postponed events, series with a moved session, a second
run, no name or value in the output; and each place that must treat a cleared row as no row.

**Locked query counts:** new ones for the archive (17) and «گذشته» (16: one more than the page's 15, for the links). None of
the existing ones changed.

**Browser check** (headless Chrome, 1280 and 375 px, scratch SQLite copy): «گذشته», the archive, the panels' link pages, the
report with the sentence, and the admin's rows. No sideways scroll.

## 8. Discrepancies and older problems found

- `docs/apps/online_classes.md` said personal rows are kept until someone deletes them. Now corrected.
- The admin page that reveals a series' access row didn't name the series. Fixed in its own commit.

## 9. Open questions and manual actions

- **If Phase 2 isn't deployed yet,** its checklist no longer fits `main`: it stops at any migration other than 0003–0008,
  and `main` now has 0009 and 0010 too. Either deploy commit `f35503a` (the end of Phase 2) with that checklist and this
  part later, or deploy both together with the checklist extended to 0003–0010.
- **At this part's deploy:** back up, migrate (0009, 0010), `collectstatic` (`online.css`, `manage.css`), restart.
- **The clearing does not start by itself.** Run the dry run first and read the counts. Rows older than 30 days, from Phase 1
  on, are all cleared by the first `--apply`. Then decide whether to put it in cron
  (`docs/apps/online_classes.md` §12.4).
- **Old database backups** still hold what was cleared.
- **Who to brief:** teachers, that a «کارنامه» is one link for everybody and must not show other students' grades. Admins, to
  set the subject on weekly classes: without it their teachers can't add the recording.
