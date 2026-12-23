# [0.1.0] - 2026-02-07

## Added

### Teacher Dashboard

- Each day schedule
- Submit sessions
- Get Report from sessions

# [0.2.0] - 2026-06-07

### Student Dashboard

- Weekly schedule page
- Subject-based session history
- Homework overview

### Documentation

- README
- Database documentation
- Architecture decisions document

# [Unreleased]

## Added (online classes Phase 3, Part B)

- «تقویم» on the student's online page: a month of their classes, exams and meetings with the closures of their own class; a class still held on a closed day says so. Each entry leads to its card. No link or password is on it, and opening it doesn't clear «جدید» or «تغییر کرد».
- The director's «کلاس‌های آنلاین» can be filtered by grade and event type, together with the branch and the tabs. A report leads back to the same place in the list.
- No migration. Details in `docs/plans/2026-12-online-classes-phase3-b.md`.

## Added (online classes Phase 3, Part A)

- Recordings and one shared «کارنامه» link on a class or exam that was held, sessions of weekly classes included, from the admin and the teacher and supporter panels. A subject's teacher can add them to the school's own events when every class the event reaches is theirs in that subject; otherwise the report page tells them to ask the school.
- Students see them on «گذشته» and on the new «آرشیو» page: the current academic year, by subject and month. A recording can have a last day, after which it is hidden and its link is refused.
- New command `clear_online_access`: 30 days after an event (or a weekly class's last session) has ended, it empties personal links, usernames, passwords, codes and notes (new setting `ONLINE_ACCESS_RETENTION_DAYS`). A dry run unless `--apply`; it has to be run by hand or from cron.
- Migrations `online_classes` 0009 and 0010. Details in `docs/plans/2026-12-online-classes-phase3-a.md` and ADR-030.

## Fixed (online classes Phase 3, Part A)

- «حذف دسترسی‌های شخصی» deleted the passwords of a postponed exam once its old time had passed. An active postponed event no longer counts as ended.
- The admin page that reveals a weekly class's access row shows the class's name.

## Added (online classes Phase 2, Part B)

- «کلاس‌های آنلاین» in the teacher and supporter panels: they add and edit online classes and exams for their own classes only, see who opened the link (with Excel), leave a student out with «نشان نده», and enter personal login details one by one or from Excel. Stored details are never shown back.
- Supporters can also publish announcements for their classes («اطلاع‌رسانی» or «مهم»), with «متوجه شدم».
- «گزارش کلاس‌های من»: read-only reports on every online class, and for supporters every announcement asking for «متوجه شدم», that reaches their classes, whoever made it.
- «کلاس‌های آنلاین» in the director panel: today, upcoming, past and acknowledgement announcements, with counts by class and no names.
- The admin's event and announcement lists show «ثبت‌کننده».

## Fixed (online classes Phase 2 follow-ups)

- Duplicating an occurrence of a weekly online class failed with an error. The copy is now a standalone event, outside the series.
- The count on «کلاس‌های آنلاین» in the student sidebar covers only events starting within 7 days (new setting `ONLINE_BADGE_DAYS`), plus live and postponed ones. A new weekly class no longer adds all its dates to it.
- The blog sitemap test no longer fails between 00:00 and 03:30 Tehran time. The sitemap itself was right.

## Added (online classes Phase 2, Part A)

- Student groups («گروه دانش‌آموزی»): a named list of students of one branch and year, usable as an audience for events, weekly classes and announcements.
- Weekly online classes («کلاس آنلاین هفتگی»): weekdays, one time and a date range make real occurrences. Editing the series updates future occurrences; an occurrence edited on its own leaves the series until «برگرداندن به سری». The school calendar's official holidays cancel occurrences (unplanned closures too, if the series asks); a closure of only part of the audience is listed on the series page. Personal login details can be entered once for the whole series. New command `sync_online_series`.
- Students see «جدید» or «تغییر کرد: زمان / لینک / وضعیت / اطلاعات ورود» on cards, and a count on «کلاس‌های آنلاین» in the sidebar. The event page lists recent changes, and can create an urgent banner when the time, link or status changes within 72 hours of the start.
- «ورود» goes through the school's own link, which counts who opened it; the event's summary and student list show «باز کرده / باز نکرده», with a filter and Excel export (permission `view_open_report`).
- Announcements can ask for «متوجه شدم»; the summary shows who acknowledged, with the same filter and export.
- Settings `ONLINE_NEW_DAYS` (7) and `ONLINE_URGENT_CHANGE_HOURS` (72).
- Migrations `online_classes` 0003–0008. Details in `docs/plans/2026-11-online-classes-phase2.md` and ADR-028.

## Changed (online classes: audience summaries and student lists)

- The event and announcement admin pages show one line of counts: audience, plus with a row and without a row for personal events. Below it is a per-class table, collapsed by default and ordered by grade and section. Students are never listed one by one, and the query count is fixed whatever the audience size.
- Each count opens a new student list page for that item: search by name, student code or national code (not shown), a class filter, «با ردیف / فقط بدون ردیف», and 100 per page. For a personal event, a missing student has «افزودن ردیف», which opens the access row form prefilled with the event and the student. The student must be in the audience and the admin's branches. After saving, the admin returns to the same filtered page; only a same-site link to that list is accepted.
- A branch admin sees counts and names of their own branches only («فقط دانش‌آموزان شعبه‌های شما»), including on whole-school items they can view. This closes a gap where a whole-school event's «بدون ردیف» list showed names from every branch.
- The event page no longer lists existing access rows. Its inline only adds new ones, and `ONLINE_ACCESS_INLINE_MAX` is removed.
- The Excel import preview lists only rows with an error or a warning; valid rows are counted per class.

## Fixed (online classes: student pickers)

- «دانش‌آموزان» and «دانش‌آموزان مستثنا» on the event and announcement admin pages rendered every student profile as a checkbox, twice, including other branches' students for a branch admin. A `formfield_overrides` for every ManyToManyField stopped Django's autocomplete from applying. They're now server-side autocomplete pickers: current students in the admin's branches only, searchable by name, student code and national code, and showing name, code and class. A forged id is still refused on save. The access row's student picker uses the same scoped search.

## Fixed (online classes: allowed domains)

- A link pasted from a Persian messenger was refused as «جزو دامنه‌های مجاز این پلتفرم نیست» even though its domain was allowed. The invisible direction mark it carried had become part of the host. Links are now cleaned before being checked, and the cleaned link is stored and rendered: bidi and zero-width marks are removed everywhere, and ZWNJ is removed from the scheme and host only. This applies to events, access rows (form and Excel import), the platform's support link and announcement buttons. A host that is still not plain ASCII is refused (no IDN hosts).
- A platform's «دامنه‌های مجاز» are normalised on save (scheme, path, port, `*.`, `www.`, spaces, invisible characters, Persian digits, case), and each unusable line is named in the error. `www.example.com` and `example.com` now accept each other, also for rows saved before the fix.
- The domain error names the link's host and lists the platform's allowed domains.
- The student page now shows the platform's support link only through the render-time check, like the other links.
- Migration `online_classes.0002` changes only the help text (no database effect).

## Added (online classes and announcements, Phase 1 of 3)

- New app `online_classes` (`docs/apps/online_classes.md`, ADR-027): platforms, online classes and exams, per-student access rows and announcements, all managed in the admin. No notifications, no tracking, no platform APIs.
- Student panel: banners and a «کلاس‌ها و آزمون‌های آنلاین» card on the dashboard, and `/student/online/` with «امروز», «پیش‌رو» and «گذشته». Every page works without JS and at 375 px. Sidebar item «کلاس‌های آنلاین».
- Audiences: whole school, branches, grades, classes, students, exclusions; nothing selected means nobody.
- The join button opens 15 minutes before the start (`ONLINE_JOIN_LEAD_MINUTES`, per-event override). `credentials_lead_hours` can show personal credentials earlier so families can test the login. A postponed event stays in «پیش‌رو» with «زمان جدید اعلام می‌شود» until an admin edits it.
- Personal passwords, codes and links are encrypted at rest (`ONLINE_ACCESS_KEYS`; production won't start without it). `reencrypt_online_access` rotates the key. The admin shows `••••••`; `view_access_secret` allows revealing one row, written to the admin history.
- Excel import of access rows, from a template generated per event, with a masked preview and all-or-nothing confirmation.
- Admin: duplicate an event as a hidden copy, clear the rows of ended events, «ساختن اطلاعیه» from an event, branch scoping for non-superusers.
- `cryptography` is pinned in `requirements.txt`.

## Changed

- `core/moments.py` holds the UTC and Jalali moment helpers (from the blog) and `core/spreadsheet.py` the Excel reading (from the calendar importer). Blog and calendar behaviour is unchanged.
- `Subject.icon` holds the icon map; `ClassSubject.icon` delegates to it.
- `StudentProfileAdmin` has `search_fields`, for the student pickers; results are branch-scoped only for requests from `online_classes`.

## Fixed (student pages)

- The dashboard no longer returns a 500 for a student with no enrolment; it shows an empty state.
- `sessions_list` and `session_list_json` no longer fail for a student with enrolments in two years.
- `docs/apps/student.md` corrected: `school_class`, `enrollment_date` and `status` are on `StudentEnrollment`, not `StudentProfile`; URLs, the dashboard and the admin updated.

## Fixed (blog follow-ups)

- The login page no longer throws a JavaScript error: `accounts/js/login.js` only adds its listener when `.form-container` and the username input exist (the login page has neither); no change where they exist.
- A user whose role is student but who has no `StudentProfile` no longer gets a 500 on every page (the public site, the blog, …): `student.context_processors.student_info` gives them no student details, and the page renders without them. The student panel itself still refuses them with a 403, as before.
- `requirements.txt` notes that `tinyhtml5` is imported directly by `blog/content.py`, so it stays pinned even if WeasyPrint changes.

## Added (school blog, Phase 3 of 3: «نوشته‌های من», the authoring area)

- Authors write in their own panel (`/blog/write/`, `docs/apps/blog.md` §7): teachers in the teacher panel, supervisors, the counselor, the director and the system admin in the `base.html` panel. A list of their posts by status (a returned draft shows the editor's note), the editor (Trix, cover, category, tags, SEO, slug until first published), «ذخیره پیش‌نویس», «ارسال برای بررسی» with the privacy acknowledgement, «پس گرفتن», «بایگانی», «برگرداندن به پیش‌نویس», preview, image upload into their draft, and «معرفی من» (bio and photo). A post that isn't a draft is read-only with the reason; a published post is changed by an editor (D9). Publishing stays with the editors in the admin.
- Access: logged out → login; anyone who can't write (students, non-authors, inactive authors, accounts or staff records, roles no longer eligible) → a 403 page that says to ask the website admin; another author's post → 404.
- Sidebar item «نوشته‌های من» for authors in the teacher panel and the other panels (not students). The check is lazy: one query on panel pages, none on public pages. Locked query counts of panel pages go up by one (see the report).
- Login: a counselor (or any user without a panel or staff flag) who can write lands in «نوشته‌های من».
- Docs: `docs/apps/accounts.md` corrected (a user reaches ClassSubject through Staff, TeacherProfile and TeacherAssignment; `national_code`, `must_change_password`, the director and blog author relationships).

## Added (school blog, Phase 2 of 3: the public blog)

- The blog is public at `/blog/` (`docs/apps/blog.md` §6): the blog home (featured posts, latest posts, sections, tags), section, category, tag and author pages, search (`?q=`, at least two letters), and the post page with a table of contents, reading time, share and copy-link, the author box, related posts and the previous/next post in the same section. Everything works without JS; `blog.js` only adds the copy button and a calmer masthead on later pages.
- Design «روزنامه دیواری»: a school wall newspaper (paper sheets, pins and stickers) in `blog/static/blog/css/blog.css`, inside the public site's navbar and footer; print styles for the post page.
- One public rule (`blog.models.post.public_q`): published, its publish time passed, its section active. Drafts, scheduled and archived posts are a 404 everywhere; editors and the author see them through «پیش‌نمایش» (`/blog/preview/<id>/`, linked from the admin and the review page).
- Search engines and readers: canonical, Open Graph and Twitter tags, `BlogPosting` and `BreadcrumbList` JSON-LD, Atom feeds for the blog and each section (summary only), `/sitemap.xml` (public pages and blog) and `/robots.txt` (panels, admin and preview disallowed; search results are `noindex`).
- Security: blog pages send a strict Content-Security-Policy (no inline scripts or styles; the JSON-LD block is data); bodies are sanitized again on output.
- Public site: the navbar's «وبلاگ» row now links to `/blog/` and the unused «مقاله» row is hidden, never deleted (`website.0014_blog_menu`, data only, reversible, skips rows an admin changed); the navbar marks the current section. A teacher card on «معلمان» links to its author's blog page while that page exists (one extra query on that page).
- Fixed: on SQLite a re-saved post could drop out of the blog for 3.5 hours (django_jalali stores datetimes with their own offset there); post moments are now stored in UTC. PostgreSQL was not affected.

## Added (school blog, Phase 1 of 3: foundations; not public yet)

- New `blog` app (ADR-026, `docs/apps/blog.md`): sections («پرورشی» and «مشاوره» seeded), categories, tags, authors with per-section grants, posts with inline images. Nothing is public yet; editors work in the admin.
- Authors: a `BlogAuthor` per person, created by the website admin, with the sections they may write in («نویسندگان وبلاگ»). Only teachers, counselors, supervisors, the director and the system admin can be authors (`BLOG_AUTHOR_ROLES`); never students. An inactive account, author row or staff record, or a role leaving the list, stops writing at once.
- Workflow in `blog.services`: draft → submitted (privacy acknowledgement) → published now or scheduled (every review checklist line ticked) → archived; return to the author with a note; no hard delete. Admin: «بررسی و انتشار» page per post, «در انتظار بررسی» queue, bulk publish with a confirmation page, unpublish, feature. Editors are staff with the new `blog.publish_post` permission.
- Rich text: Trix 2.1.19 vendored in `static/vendor/trix/` (README with version, source and SHA-256), Persian toolbar, image upload into a saved post. Every body is reshaped and sanitized on save with an `nh3` allow-list (new dependency `nh3==0.3.7`): no scripts, styles, event handlers, iframes, hotlinked or `data:` images. Images are re-encoded without metadata.
- Persian text: titles, names and tags normalised (ي/ك, spaces, ZWNJ); tags are one per spelling.
- Settings: `BLOG_AUTHOR_ROLES`, `BLOG_WORDS_PER_MINUTE`, `BLOG_PAGE_SIZE`, `BLOG_MAX_TAGS_PER_POST`, `BLOG_FEED_ITEMS`, `BLOG_TOC_MIN_HEADINGS`.
- Migrations: `blog.0001_initial` (tables, constraint, indexes, permission), `blog.0002_seed` (page row and two sections; create only; reversible).
- Docs: `docs/apps/blog.md`, `docs/database.md`, `docs/database-mermaid.md`, ADR-026, ADR-025 (a consequence line).

## Added (public «معلمان» page)

- New public page `/teachers/` (`website:teachers`, GET/HEAD): an intro, the published teachers grouped by department with filter chips (`?group=<id>`; works without JS, `teachers.js` swaps a `?partial=1` fragment), and a closing call to action to the contact page. Each teacher shows a portrait (or their initial), name, specialty and experience; their own sentence is written in red pen on a strip of notebook paper; «درباره …» opens the bio and education. A link `/teachers/#<slug>` opens that teacher.
- One teacher list for the whole site: `LandingTeacher` now has «نمایش در صفحه معلمان» and «نمایش در صفحه اصلی» ticks (both off for new teachers; existing ones stay on the home page), a group, experience, education, quote, bio and a unique slug. It is edited in its own admin list «معلمان سایت» instead of an inline on «مدیریت صفحه اصلی». Page texts and groups: «صفحه معلمان».
- The landing page's teachers row links to the new page («آشنایی با همه معلمان», editable, hidden when blank).
- Privacy (ADR-025, amended):
  - teacher photos are only the ones uploaded on the card; the account avatar is never shown (also on the landing page, which now shows the initial instead);
  - names never fall back to the username;
  - teachers linked to someone who has left are hidden on both pages;
  - only the user's name and the profile's field of study are read from school records; a test checks that no other personal field reaches the pages;
  - uploaded photos of people (teacher cards and «همکاران ما» on the about page) are re-encoded without metadata, so no phone GPS position is published.
- Migrations:
  - `website.0009_teachers`: tables and fields;
  - `0010_seed_teachers`: the page row and slugs; creates no teachers or groups;
  - `0011_teacher_slug`: drops `LandingTeacher.page`, makes `slug` unique;
  - `0012_teachers_menu`: the «معلمان» menu row still at `#` → `/teachers/`;
  - `0013_hide_seed_teachers`: deactivates the four invented seed teachers where untouched.
  
  All are reversible, and admin-edited rows are left alone.
- Docs: `docs/apps/website.md`, `docs/database.md`, `docs/database-mermaid.md`, ADR-025, `docs/apps/staff.md` (stale `national_code` / `is_homeroom_teacher` entries removed), report `docs/plans/2026-10-teachers-page.md`.

## Added (public «درباره ما» page)

- New public page `/about/` (`website:about`, GET/HEAD), for parents choosing a school. Sections, in order:
  - hero: the school's story in one sentence (the page's only `h1`), a photo in an arch frame, «هماهنگی بازدید از مدرسه» → `/contact/`;
  - «داستان ما»: the story and a timeline of milestones along a blue-ink pen line, which draws itself as the story scrolls by where the browser supports it and motion is allowed (CSS only);
  - the director's words;
  - mission, vision and values;
  - «در نسل قلم، بچه‌ها…» (teaching approach, robotics, art, sport);
  - headline numbers;
  - «همکاران ما» (leadership and office staff only; teachers get their own page);
  - a photo gallery (swipeable strip on phones);
  - the branches (the contact page's locations: name and address, linking to `/contact/`);
  - a closing call to action.
- Everything is edited in the admin under «صفحه درباره ما» (`AboutPage` with `AboutMilestone`, `AboutValue`, `AboutHighlight`, `AboutFact`, `AboutPerson`, `AboutPhoto` inlines, one switch per section). Numbers and years are typed text, never computed (ADR-025). A person may link a staff member for the name; the photo is only one uploaded on the page, never the account avatar (initial otherwise).
- Migrations:
  - `website.0006_about`: tables.
  - `0007_seed_about`: page row, four values, four highlights; milestones and numbers as inactive examples; no people or photos; the director's words off. Creates only.
  - `0008_about_menu`: «درباره ما» menu and footer rows still at `#` → `/about/`; the «کلاس ها» menu item still at `#` is deactivated, not deleted. Reversible; edited rows untouched.
- `index.css` defines the shared action colour `--lp-action` / `--lp-action-hover`; `contact.css`'s `--ct-action*` now reference it (no visual change; computed styles verified identical).
- Docs: `docs/apps/website.md`, `docs/database.md`, `docs/database-mermaid.md`, ADR-025, report `docs/plans/2026-10-about-page.md`.

## Added (public «تماس با ما» page)

- New public page `/contact/` (`website:contact`), in the landing page's look: hero with a call button and «پیام بگذارید», the footer's social links (those not set to `#`), school-wide phones / mobiles / email with copy buttons, one address block per branch (address, working hours, phones, a map picture in the landing page's blob frame, Neshan / Balad / Google Maps links) and a contact form drawn as a notebook page. Below 768px, a phone bar with «تماس با دفتر» and «مسیریابی» (under the nav drawer, safe-area aware, hidden while typing).
- Everything is edited in the admin under «صفحه تماس با ما» (`ContactPage` with `ContactLocation`, `ContactChannel`, `ContactTopic` inlines, one switch per section). A location linked to a branch shows the branch's name, address and phone unless overridden; locations of inactive branches are hidden.
- Contact form: name, mobile (Persian digits and `+98` accepted), topic, branch (with two or more), message; Persian errors linked to their fields; Post/Redirect/Get with the confirmation inside the form. Messages are stored in «پیام‌های تماس با ما», read-only except «پیگیری شد»; no email is sent.
- Spam protection (ADR-024): honeypot, signed render time (3 s minimum, 2 h maximum), and a rate limit counted in the database: 3 per 10 minutes per mobile and per device, 50 per device per 24 hours (HTTP 429). Only an HMAC of the IP is stored.
- New settings: `CONTACT_RATE_LIMIT`, `CONTACT_DAILY_LIMIT`, `CONTACT_MIN_FILL_SECONDS`, `CONTACT_MAX_FORM_AGE_SECONDS`, and `CLIENT_IP_HEADER` (environment variable; the CDN's client-IP header in production, see `docs/apps/website.md` §5).
- Migrations: `website.0003_contact` (tables), `0004_seed_contact` (page row, five topics, one location per active branch; creates only), `0005_link_contact_menu` (the «تماس با ما» menu and footer rows still at `#` now point to `/contact/`; reversible).
- `template/base.html`: `messages` and `viewport` blocks (default output unchanged).
- Docs: `docs/apps/website.md` (§5: spam rules, client IP behind the CDN, permissions for office staff), `docs/database.md`, `docs/database-mermaid.md`, ADR-024, report `docs/plans/2026-10-contact-page.md`.

## Changed (director panel: daily attendance at a glance)

- The director panel is rebuilt around the supporters' daily attendance, for a reader who wants the school's situation at a glance (ADR-023): plain Persian sentences with names, larger text and tap targets, only green / yellow / red with words, percentages as secondary text only.
- Home `/director/` («وضعیت امروز»): «امروز X دانش‌آموز غایب هستند (Y نفر موجه)», late on its own line, «حضور و غیاب A از B کلاس ثبت شده است»; the classes without attendance today with their supporter (or «پشتیبان ندارد»), shown only once the class's first lesson has ended plus 15 minutes; today's absent students by class with the supporter's description; this month's frequent absences; the next holiday. Thursday, Friday and closures say «امروز تعطیل است» with the reason and the next school day.
- `/director/attendance/` (today / this week / this month, default this month; and branch): absent students per day (holidays marked, never zero, with a table version), a classes table with the supporter, absent days and two labels (absences: «وضعیت خوب» / «نیاز به توجه» / «غیبت زیاد»; recording: «همه ثبت شده» / «n روز ثبت نشده»), frequent absences with each student's days. Daily attendance only: ranges start at 1 Aban 1405, with a note when cut.
- Removed until curriculum budgeting («بودجه‌بندی») exists: the execution page (`/director/execution/` now redirects to `/director/`, 302), KPI cards, previous-period comparison, execution and content rates, branch / grade / class drill-downs, the alerts and the year-long engine run; the grade filter, custom ranges and «از ابتدای سال»; the `DIRECTOR_ALERT_*` defaults.
- New settings (school policy, to review after the first month of real data): `DIRECTOR_FREQUENT_ABSENCE_DAYS = 3`, `DIRECTOR_CLASS_ABSENCE_YELLOW = 5`, `DIRECTOR_CLASS_ABSENCE_RED = 10`.
- Shared layer (no behaviour change for supervisors or `analytics`): `attendance.services.class_day_statuses` (recorded / missing / pending / closed per class and day, pinned to the supervisor's overview and the engine by tests); `planned_class_days(…, closures=)`; the readers accept a queryset of enrollments; `analytics.definitions.slot_deadline` (the engine's grace, moved); `supervisor.selectors.class_supervisors`.
- The daily summary table's 1 Dey 1405 deadline is dropped: measure the slowest pages on production in mid-Bahman 1405 and build it only if one passes 1 second (`docs/apps/analytics.md` §8).
- Docs: `docs/apps/director.md` rewritten, ADR-023, `docs/apps/analytics.md` §5 / §8, `docs/apps/attendance.md`, report `docs/plans/2026-10-director-daily-attendance.md`.

## Added

### Daily Attendance (grade supporter)

- Attendance is taken once a day per class by the grade supporter («پشتیبان»), from 1 Aban 1405 (`ATTENDANCE_DAILY_START_DATE`): new `DailyAttendanceSheet` (one per class and day) and `DailyAttendance` (one per student; present / absent / late / excused, description, who changed it and when). Migrations `attendance` 0003–0005.
- Sheet page `/attendance/daily/<class id>/?date=`: everyone «حاضر» by default, only the exceptions marked; saving twice edits the same sheet; a later change (e.g. absent → late) records who made it. Only the class's supporter, superusers and staff admins of its branch with `attendance.change_dailyattendancesheet` (others 403). A sheet only on days the class's timetable has an open lesson, from the cutoff to today.
- Supervisor «حضور و غیاب» page rebuilt for the morning routine: every class with «ثبت شده / ثبت نشده / تعطیل / بدون کلاس» for a chosen day (today by default), missing ones highlighted and linked to their sheet; the follow-up list of one class (absent, late, excused, with phone numbers). Dashboard card «حضور و غیاب امروز».
- `attendance.services`: the one place that reads the per-session archive before the cutoff and the daily sheets after it (`get_absences`, `attendance_counts`, `student_tallies`, `session_counts`, and the engine's tallies).
- Admin: daily sheets with their records (branch-scoped).
- Docs: `docs/apps/attendance.md`, ADR-022, report `docs/plans/2026-10-daily-attendance.md`.

## Changed (daily attendance)

- Teachers no longer take attendance: saving a session goes back to the session list, the session list's «حضور و غیاب» button is gone, and the per-session attendance page is a read-only archive (403 for teachers for sessions from the cutoff on; supervisors are sent to the daily sheet).
- `Attendance` is renamed `SessionAttendance` (same table, every row kept, read-only; view-only admin). Permission codenames follow (`*_sessionattendance`); existing grants are kept.
- Attendance metrics (director panel, supervisor dashboard, session drawer) read daily sheets from the cutoff on: «غیبت موجه» counts as an absence; "attendance recorded" counts class-days with a sheet; the director's alert and list «جلسات بدون حضور و غیاب» became «روزهای بدون حضور و غیاب»; daily attendance appears at class level and above, not per subject or teacher.

### Director Panel (Phase 1, read-only analytics)

- New role «مدیر مدرسه» (`User.Roles.DIRECTOR`, migration `accounts/0004_director_role`, choices only); the system admin's role is relabelled «مدیر سامانه»
- `director` app at `/director/`: only the director and superusers; other roles are sent to their own dashboard; GET only
- Dashboard: active students, classes, teachers; attendance, execution and content rates with the change vs the previous period of as many teaching days; both branches side by side; teaching days elapsed / remaining, days lost to closures and closures of the next 30 days; alerts (classes under 85% attendance and teachers with 3+ unregistered slots over the last 7 teaching days, held sessions without attendance after a day, conflicts with the calendar), thresholds in settings
- Execution page: expected slots held / cancelled by the teacher / unregistered, lost to closures, compensatory sessions and makeup coverage; drill-down branch → grade → class → class subject, a per-teacher view, the same subject across the classes of a grade, the conflicts
- Attendance page: daily attendance rate with closure days marked (Chart.js, with a table twin), comparison by branch → grade → class, students with the most absences, sessions without attendance
- Filters on every page as GET parameters (presets, custom Jalali range, branch, grade), opening on this Jalali month; empty states; usable on a tablet; a fixed number of queries per page, locked in tests
- `analytics` app: the single definition of every metric (scope, slot engine, breakdowns, teaching days, previous period); `academic_calendar.services.match_sessions` (the legacy bell-less fallback, now shared by the sync, the supervisor and the teacher dashboard); `AttendanceQuerySet.delivered()` / `status_counts()`
- Chart.js 4.5.1 vendored under `static/vendor/chartjs/`
- Documentation: `docs/apps/analytics.md`, `docs/apps/director.md`, ADR-019 to ADR-021, `docs/plans/director-dashboard.md` and `docs/plans/director-dashboard-phase1.md` (final report)

### Academic Calendar (holidays and closures)

- `academic_calendar` app with `CalendarEvent`: official holidays and unplanned closures, scoped by branches, grades and bells (empty = all), soft-deleted with `is_active`
- Automatic «تعطیل» (`HL`) sessions for every closed timetable slot (class subject + date + bell), linked to the event; never numbered, excluded from every session count (`SchoolSession.objects.counted()`); idempotent sync (`academic_calendar.services.sync_cancelled_sessions`) after event, import and timetable changes; held sessions in closed slots are reported as conflicts, never overwritten
- System admin: event list with cancelled-session counts and deactivate/activate actions, impact message after saving, «تعطیلی اضطراری» quick form, «تداخل‌ها» conflicts page, Excel import with a downloadable template, per-row validation preview and all-or-nothing confirmation
- Management commands `sync_calendar_sessions` (`--from/--to`, `--year`, `--dry-run`) and `backfill_session_bells` (dry run by default, per-session report, `--csv`, `--apply`)
- `SchoolSession.bell`, `calendar_event`, `is_auto_created`; unique `(class_subject, date, bell)`; migration `teaching/0004_session_slot_and_holiday`
- Teacher weekly schedule shows one dated week with previous/next navigation; every lesson links to the session form for that slot, and future, already recorded and holiday slots say why they cannot be recorded (works without JavaScript)
- Session form: required bell, prefill from `?date=&bell=`, and server-side slot rules (not in the future, no Friday, Thursday only for compensatory sessions, not closed, not already recorded, held sessions only in timetable slots)
- Supervisor training sessions page: per-class-subject «تعطیل» column and KPI note
- Documentation: `docs/apps/academic_calendar.md`, `docs/database-mermaid.md` (ER diagram), ADR-016 to ADR-018

### Supervisor Panel

- Training sessions page (جلسات آموزشی): sessions per teacher, subject and class, with GET filters (academic year, teacher, subject, class, Jalali date range with week / month / year shortcuts, status), KPI cards, sorting, pagination and progress against the weekly timetable
- Session timeline per class subject, expandable in the table or as its own page, marking sessions without content and long gaps
- Session detail in a drawer or as its own page, with content, homework, activity, notes and attendance counts
- Supervised teachers page (معلمان من): cards or table, search, subject / year filters, sorting, session statistics and an inactivity marker, linking to the teacher's sessions
- Database index on `SchoolSession(class_subject, date)`

## Fixed

- The student dashboard and session list no longer load Font Awesome from cdnjs (the vendored copy in `static/assets` was already loaded)
- The vendored persian-datepicker's demo pages (`dist/*.html`, loading Bootstrap and jQuery from CDNs) and font sample page are deleted: no HTML file references an external host any more
- The student session list JSON no longer fails on sessions without content

- The attendance page (`/attendance/<session id>/`) required no login and no ownership: it now needs a login and is limited to the session's teacher, a supervisor of its class, a superuser, or a staff admin with `attendance.change_attendance` on the class's branch (`attendance/permissions.py`); anyone else gets 404

## Changed

- Supervisor training sessions «پیشرفت» column is the analytics engine's execution rate, the number the director dashboard shows: expected slots held by a session recorded in that slot (HD, or JB in a regular slot), over open expected slots; a slot of today counts once its bell ended + 15 minutes. It used to count every HD + JB session of the range (sessions on days without a slot, Thursday compensatory sessions and sessions in closed slots included), so it could pass 100%. `academic_calendar.services.count_open_slots` and the `delivered_count` annotation are removed
- Supervisor training sessions: the number of compensatory sessions made up outside the timetable («n جلسه‌ی جبرانی») is shown under «پیشرفت», for every row, so make-up work stays visible now that it no longer raises the rate
- One attendance rate everywhere: records that are not absent (present **and late**) over all records of held and compensatory sessions (`analytics.definitions.attendance_rate`). The supervisor dashboard's «نرخ حضور دانش‌آموزان» used to count «حاضر» only (late lowered it) and included records of cancelled sessions; it now shows the same number as the director dashboard
- Session numbers follow teaching order (date, then bell) and are renumbered on every save/delete: recording a missed past session shifts the later numbers
- Teacher dashboard: each bell is its own session (a double period is recorded when both bells are); closed lessons are shown and are not pending
- Supervisor «نیازمند پیگیری» matches sessions per bell and never reports closed slots; coverage leaves closed slots, Thursdays and Fridays out; the timeline orders by date and bell and shows holidays without counting them
- Student and teacher session lists, supervisor timeline/detail and reports show holiday sessions with their reason and no number
- No new timetable slot may be put on Thursday (model, bulk writes and the admin timetable editor)
- Supervisor pages redirect logged-out users to the login page instead of returning 403

### Documentation

- `docs/apps/supervisor.md`, ADR-014 and ADR-015
