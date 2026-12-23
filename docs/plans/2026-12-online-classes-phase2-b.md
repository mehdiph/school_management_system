# Report: online classes Phase 2, Part B (teacher and supporter panels, director counts)

**Status:** built on `feature/online-phase2-b` (from `main` at `f5fe4bd`), reviewed and approved, **merged into `main`
(`--no-ff`, `b1a0c5c`) and pushed on 2026-12-23. Not deployed.** No migration. Plan: `docs/plans/2026-11-online-classes-phase2-plan.md` §6 (approved 2026-12-23,
with D28 added and D24 changed). Part A's report: `docs/plans/2026-11-online-classes-phase2.md`.

## 1. Summary and reasoning

- **Teachers and supporters** get «کلاس‌های آنلاین» in their own panel: they schedule for their own classes, see who
  opened the link, leave a student out and enter personal login details. Supporters can also publish announcements.
- **«گزارش کلاس‌های من»** (D28) shows read-only reports on every item that reaches their classes, whoever made it.
- **The director** gets counts by class, with no names.

Changing and seeing are two separate rules (`own_items`, `reported_items`), both built on one `PanelScope`. The admin's
list, import and saving were moved into plain functions first and are shared, not copied.

**Rejected alternatives** (ADR-029): the existing branch scope (far wider than a teacher's classes, and skipped for a
superuser); items shared between a class's teachers; a warning instead of an error for an imported code outside the
audience (it would print the name).

**Fixed after review:** the first version of «گزارش کلاس‌های من» ignored D28's time range and listed every event by
`-start_at`, so a weekly series put its farthest session first and today's class on the last page. Events are now on the
student tabs (today by default, upcoming, past), and the tab is kept in the page links and through a report back to the
list. The announcements list and an event's own report page have no time limit, as approved.

## 2. Files changed / added

| Area | Files |
| --- | --- |
| Rules | New `online_classes/permissions.py`; `audience.py` (`reaches_classes`, `wholly_within_classes`, `excluded_in_classes`, `class_ids`) |
| Shared with the admin | New `online_classes/reports.py`; `services.py`, `importer.py`, `import_template.py`, `forms.py` (optional scope); `admin.py` is shorter; `_import_tables.html` and `_import_guide.html` are partials of both import pages |
| Panels | New `manage_views.py`, `manage_forms.py`, `manage_urls.py`, `templates/online_classes/manage/`, `css/manage.css`; `teachlog/urls.py`; both sidebars |
| Director | New `director/online.py`, `online.html`, `online_report.html`; `views.py`, `urls.py`, `_filters.html` (keeps the tab) |
| Admin | «ثبت‌کننده» column on events and announcements |
| Docs | `docs/apps/online_classes.md` §11, `director.md` §3.5, `supervisor.md`, ADR-029, `changelog.md`, `CLAUDE.md` (ADR range) |

## 3. Models and migrations

None. `makemigrations --check` reports no changes. Rolling back is a code rollback; items made in the panels are ordinary
events and announcements and stay editable in the admin.

## 4. URLs, views and permission rules

URLs: `docs/apps/online_classes.md` §11.2 and `docs/apps/director.md` §3.

| Who | Gets |
| --- | --- |
| Teacher | Own events; reports on events reaching their classes (an event with a subject only where they teach it). Announcement pages: 404 |
| Supporter | Own events and announcements; reports on events and «متوجه شدم» announcements reaching their classes |
| Someone else's item, an occurrence, an item outside the scope, a «فوری» announcement | 404 |
| A teacher or supporter who is also staff or superuser | The same scope, nothing more |
| Director (and superuser), GET only | Counts by class; other methods are 405 |
| Any other role, logged out | Redirected, as the panels already do |

## 5. Settings

None added. The panels use `ONLINE_ACCESS_IMPORT_MAX_ROWS` and `ONLINE_PAST_DAYS` as the rest of the app does.

## 6. Decisions taken

Approved: D16–D28. Resolved during the work, all consistent with the plan:

- **A lesson or event set by an admin is kept.** If an admin linked an author's item to a lesson or event that isn't
  theirs, that one stays in the dropdown, so saving doesn't silently clear it. No other foreign id is accepted.
- **The stored username is shown** in its field; it isn't one of the encrypted secrets, and the admin shows it too.
- **The director's report page opens for any branch.** An item that reaches nobody in the chosen branch says so, rather
  than giving a 404.
- **The import preview keeps the «کد ملی» column**, which only repeats what the author's own file says.

## 7. Tests

101 new tests: scope and ownership (19), pages and forged fields (31), student list and exclusions (10), personal rows,
import and secrets (15), reports on others' items (17, six of them on
the time tabs with a long series), director (9). The access tests walk the URLconf, so a new page
can't be left out. The audience matrix now checks a third direction (class to items) and groups. Three existing test
modules changed only an import path or a patch target.

| Run | Result |
| --- | --- |
| Affected apps after each step, SQLite | OK, except one commit (below) |
| Full suite at `fb04556`, PostgreSQL (six parts side by side, each with its own test database) | 1579 OK (668 + 592 + 49 + 118 + 102 + 50) in 9.5 minutes; 1484 before this branch, plus the 95 new |
| Full suite at `203f0c9`, with the time tabs, PostgreSQL (run by the reviewer; the merge has the same files) | 1585 OK |

`677dbc3` was pushed with one failing test: its locked query count was taken on a cold first request. `fc872b8`, the next
commit, fixes the test; the page itself was right.

After the review fix (time tabs), `online_classes` was run again on SQLite: 522 OK.

**Browser check** (headless Chrome, 1280 and 375 px, scratch SQLite copy): every new page in both shells and the
director's. No sideways scroll. It caught two bugs, both fixed: a stray «تا» at the top of the event list, and an empty
«باز نکرده» column on the director's report.

## 8. Discrepancies found between docs and code

- `CLAUDE.md` gave the ADR range as 001…027; ADR-028 already existed. Now 001…029.
- On SQLite only (development), Django's multiple-choice field raises an error for an absurdly large posted id. PostgreSQL
  handles it. Not changed.

## 9. Open questions and manual actions

- **At deploy:** the pending `online_classes` migrations 0003–0008 are from Part A; Part B adds none. Run
  `collectstatic` for `manage.css`. Back up first, as always.
- **Who to brief:** teachers and supporters, that stored passwords can't be read back, that opening a link isn't
  attendance, and that the filled Excel file should be deleted after the import.
- **To watch:** a teacher's reports depend on the event's subject. Admins should leave it empty for general events, or
  only that subject's teachers will see the report.
