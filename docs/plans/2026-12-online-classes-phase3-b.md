# Report: online classes Phase 3, Part B (student calendar, director filters)

**Status:** built on `feature/online-phase3-b` (from `main` at `2a69a53`), reviewed and approved, **merged into `main`
(`--no-ff`, `d2f2b18`) and pushed on 2026-12-23. Not deployed by this work;** see §9. Plan: `docs/plans/2026-12-online-classes-phase3-plan.md` (D11–D14, §3). Nothing in the code
contradicted a decision, and **no migration was needed**.

## 1. Summary and reasoning

- **Student calendar:** one month of events and of the closures of the student's own class. Each entry leads to its card.
- **Director:** grade and event type beside the branch, on the same pages.

The calendar has no rule of its own: it joins the queries behind the tabs and the archive. The tab rule became one
condition that both filters (`in_tab`) and names (`with_tab`) an event's tab, so a link can't disagree with the page.

**Rejected alternatives:** a second set of date rules in Python for the links; loading cards with their links and hiding
them in the template (the calendar never reads them); a separate phone version of the page.

## 2. Files changed / added

| Area | Files |
| --- | --- |
| Calendar | `online_classes/selectors.py`, `views.py`, `urls.py`, `models/event.py` (`with_tab`); templates `calendar.html`, `_calendar_item.html`, `_tabs.html`, `_event_card.html` (an anchor); `css/online.css` |
| Closures | `academic_calendar/services.py`: `Closures.partial_event_for` (read only) |
| Director | `director/forms.py` (`OnlineFilterForm`), `online.py`, `selectors.py`, `views.py`; templates `online.html`, `online_report.html`, `partials/_filters.html`; `css/director.css` |
| Tests | New `online_classes/tests/test_calendar.py`; additions in `test_student_pages.py`, `director/test_online.py`, `academic_calendar/tests.py` |
| Docs | `docs/apps/online_classes.md` §13, `director.md` §3.5, `academic_calendar.md`, `student.md`, ADR-030 (one line), `changelog.md` |

## 3. Models and migrations

None; `makemigrations --check` reports no changes. A rollback is the old code only.

## 4. URLs, views and permission rules

| URL | Who | Otherwise |
| --- | --- | --- |
| `/student/online/calendar/?month=1405-08` | Student | Other roles are redirected; a month outside the range is a 404 |
| `/director/online/?branch=&grade=&type=&tab=&page=` and the two report pages | Director, GET only | As before; an unknown grade or type is ignored |

## 5. Settings

None new. `ONLINE_PAST_DAYS` and `ANNOUNCEMENT_MAX_VISIBLE` also shape the calendar's links and its «اطلاعیه دارد».

## 6. Decisions taken

D11–D14 as approved. Settled while building:

- **Months start where the archive does.** In the first two weeks of a year that includes the month before it, because
  «گذشته» still shows those events.
- **An event is on the day it starts,** also if it ends on a later day; the end is then written with its date.
- **The closed-day sentence is on each event, not on the day,** so a cancelled class beside it isn't misread. It says «این
  آزمون» for an exam, and is in the past tense afterwards. An event without a link says «لغو نشده است», since
  «آنلاین برگزار می‌شود» would be untrue.
- **«اطلاعیه دارد» follows the dashboard's limit too.** The plan put it in the events query; it is a query of its own, the
  dashboard's, so that the two can't differ.
- **On the announcements tab** the type isn't shown, but is kept for the way back to the events.
- **A report's way back** now returns to the same tab, page and filters. It used to open «امروز».

## 7. Tests

32 new tests.

| Run | Result |
| --- | --- |
| Affected apps before each commit, SQLite | OK |
| Full suite at `3050dcb`, PostgreSQL (six parts side by side, each with its own test database) | **1696 OK** (780 + 592 + 49 + 119 + 102 + 54) in 9 minutes; 1664 on `main`, plus the 32 new |
| Full suite at `6e62a3e`, PostgreSQL (reported by the reviewer; the merge has the same files) | 1696 OK; `makemigrations --check` clean |

Only documents changed between the two runs.

| Asked for | Held by |
| --- | --- |
| Same rules as the tabs and the archive | The calendar's events compared with those pages, for 8 audiences, 8 times and 4 states; last year's events; a changed class |
| No way in, marks not cleared | Links, username, password, code, note and description looked for in the HTML, at a moment when the student page does show the password; the page opened twice |
| Every link opens | Each link followed and its card found: each tab, the edge of «گذشته», and 45 events of one month over three archive pages with equal end times |
| Own closures, still held | Other branch, grade, year; partial; a weekly class on an official and an unplanned closure |
| A full month | The same 19 queries with a year-long weekly series, 10 events and banners on one day, personal rows and closures of some bells |
| Director | Filters alone, combined and invalid; tabs, pages and reports keep them; no names; GET only |

**Browser check** (headless Chrome, 1280 and 375 px, scratch SQLite copy) with a year-long weekly series, five events on one
day and three closures: the calendar, the tabs, and the director's list, report and attendance page. No sideways scroll.
It caught one bug before the commit: five tabs were 16 px too wide for a phone.

## 8. Discrepancies found between docs and code

None.

## 9. Open questions and manual actions

- **At deploy:** `collectstatic` (`online.css`, `director.css`). Nothing to migrate for this part. The order for Phase 2 and
  Part A is in `docs/plans/2026-12-online-classes-phase3-a.md` §9.
- **To know:** if the archive's order, page size or month filter is changed later, the calendar's links must follow; a test
  fails if they don't.
- **To know:** a closure on a Thursday or Friday isn't shown, as approved, although an online class can be on those days.
