# Database Documentation

## Overview

The database is designed around the educational workflow of a school management system.

The core educational entity is **ClassSubject**, which represents the relationship between a school class, a subject, and a teacher. Teaching sessions, schedules, and reports are built on top of this entity.

### Main Domains

The database is divided into the following domains:

* User Management
* Staff Management
* Student Management
* Academic Structure
* Scheduling
* Teaching Sessions
* Academic Calendar
* Attendance
* Public website: contact, about and teachers pages (the other `website` CMS tables are documented in `docs/apps/website.md`)

The full entity relationship diagram (Mermaid) is in [database-mermaid.md](database-mermaid.md).

---

# Entity Relationship Overview

```text
AcademicYear
    └── SchoolClass
            ├── StudentProfile
            └── ClassSubject
                    ├── ClassSchedule ── Bell
                    └── SchoolSession ── Bell (slot), CalendarEvent (holiday reason)
                            └── SessionContent

AcademicYear
    └── CalendarEvent ── Branches / Grades / Bells (scope; empty = all)

SchoolClass
    ├── StudentEnrollment (one per student and academic year)
    └── DailyAttendanceSheet (one per class and day, taken by the grade supporter)
            └── DailyAttendance ── StudentEnrollment

SchoolSession
    └── SessionAttendance ── StudentEnrollment (archive: before the daily cutoff)

User
 ├── Staff
 │      └── TeacherProfile
 │
 └── StudentProfile
```

---

# User Management

## User

Represents all authenticated users in the system.

### Purpose

Provides authentication and authorization capabilities.

### Key Fields

| Field        | Description             |
| ------------ | ----------------------- |
| username     | Unique login identifier |
| email        | User email              |
| role         | System role: `student`, `teacher`, `supervisor`, `accountant`, `counselor`, `it`, `services`, `admin` (system admin, «مدیر سامانه»), `director` (school director, «مدیر مدرسه», read-only panel) |
| phone_number | Contact number          |

### Relationships

* One User may have one Staff profile.
* One User may have one Student profile.
* One User may teach multiple ClassSubjects.

---

# Staff Management

## Staff

Stores general personnel information.

### Purpose

Acts as the base profile for all school employees.

### Key Fields

| Field          | Description                    |
| -------------- | ------------------------------ |
| personnel_code | Internal personnel identifier  |
| hire_date      | Employment start date          |
| gender         | Personnel gender               |

### Relationships

* One-to-One with User.
* One-to-One with TeacherProfile.

---

## TeacherProfile

Stores teacher-specific information.

### Purpose

Extends Staff with educational and teaching details.

### Key Fields

| Field               | Description           |
| ------------------- | --------------------- |
| education           | Highest degree        |
| field_of_study      | Academic major        |
| teaching_experience | Years of experience   |

### Relationships

* One-to-One with Staff.
* Optionally linked from public teacher cards (`website.LandingTeacher.teacher`); only `field_of_study` is read there, as a fallback specialty.

---

# Academic Structure

## AcademicYear

Represents a school academic year.

### Purpose

Allows separation of data between different school years.

### Key Fields

| Field      | Description         |
| ---------- | ------------------- |
| title      | Academic year title |
| start_date | Start date          |
| end_date   | End date            |
| is_current | Current active year |

### Relationships

* One AcademicYear contains many SchoolClasses.

---

## Grade

Represents a school grade level.

### Examples

* Grade 1
* Grade 2
* Grade 3

### Key Fields

| Field | Description |
| ----- | ----------- |
| name  | Grade name  |
| level | Grade order |

### Relationships

* One Grade contains many SchoolClasses.

---

## SchoolClass

Represents an actual classroom.

### Examples

* Grade 4 - A
* Grade 5 - B

### Key Fields

| Field   | Description   |
| ------- | ------------- |
| section | Class section |
| year    | Academic year |
| grade   | Grade         |

### Relationships

* Belongs to one Grade.
* Belongs to one AcademicYear.
* Contains many Students.
* Contains many ClassSubjects.

---

## Subject

Represents school subjects.

### Examples

* Mathematics
* Science
* Computer Studies

### Key Fields

| Field | Description             |
| ----- | ----------------------- |
| name  | Subject name            |
| slug  | URL-friendly identifier |

### Relationships

* One Subject may be assigned to many ClassSubjects.

---

## ClassSubject

### Core Entity

This is the most important educational entity in the system.

Represents:

```text
School Class
+
Subject
+
Teacher
```

### Example

```text
Grade 4 - A
+
Mathematics
+
Mr. Ahmadi
```

### Purpose

Provides a central entity for:

* Scheduling
* Teaching sessions
* Reporting
* Student tracking

### Relationships

* Belongs to one SchoolClass.
* Belongs to one Subject.
* Belongs to one Teacher (User).
* Has many SchoolSessions.
* Has many ClassSchedules.

---

# Scheduling

## ClassSchedule

Stores weekly timetable information.

### Purpose

Defines when a ClassSubject is taught.

### Key Fields

| Field       | Description  |
| ----------- | ------------ |
| day_of_week | Teaching day |
| start_time  | Start time   |
| end_time    | End time     |
| week_type   | Week pattern |

### Week Types

| Value | Meaning    |
| ----- | ---------- |
| 1     | Week One   |
| 2     | Week Two   |
| 3     | Both Weeks |

### Relationships

* Belongs to one ClassSubject.

---

# Teaching Sessions

## SchoolSession

Represents a teaching session.

### Purpose

Stores each lesson of a ClassSubject in one **slot**: a date and a bell. The same subject can be taught twice on one day (two bells), and each is its own session.

### Key Fields

| Field           | Description |
| --------------- | ----------- |
| date            | Session date |
| bell            | The slot's bell (nullable: only sessions recorded before the field existed have none; see `backfill_session_bells`) |
| session_number  | Number in teaching order (date, then bell); NULL for holidays |
| status          | Session status |
| calendar_event  | For a holiday: the CalendarEvent that closed the slot |
| is_auto_created | Created by the calendar sync, not by a teacher |

### Status Values

| Value | Meaning      |
| ----- | ------------ |
| HD    | Held         |
| JB    | Compensatory |
| CD    | Cancelled    |
| HL    | Holiday (تعطیل): created by the academic calendar, never numbered or counted |

### Relationships

* Belongs to one ClassSubject.
* Belongs to one Bell (optional).
* Belongs to one CalendarEvent (holidays only).
* Has one SessionContent.

### Constraints and Indexes

* `session_number` is unique per ClassSubject (NULLs never collide).
* `unique_session_per_slot`: one session per `(class_subject, date, bell)` when the bell is set.
* `session_number_only_when_counted` (check): `status = 'HL'` if and only if `session_number` is NULL.
* Index `school_session_cs_date_idx` on `(class_subject, date)`: the supervisor pages read one ClassSubject's sessions in a date range and its first/last session date, which the unique constraint (`class_subject, session_number`) does not cover.

### Numbering

Counted sessions are renumbered 1..N in teaching order on every save/delete, so recording a missed past session shifts the later numbers. Use `SchoolSession.objects.counted()` for anything that counts sessions. See [apps/academic_calendar.md](apps/academic_calendar.md).

---

# Academic Calendar

## CalendarEvent

A closure of (part of) the school: an official holiday or an unplanned closure.

### Key Fields

| Field        | Description |
| ------------ | ----------- |
| academic_year | The year it belongs to |
| title        | Shown as the reason everywhere |
| event_type   | `official` (تعطیل رسمی) / `unplanned` (تعطیلی غیرمنتظره) |
| start_date, end_date | Range (Thursday/Friday inside it have no effect) |
| branches, grades, bells | Scope; empty = all (bells empty = the whole day) |
| created_by   | The admin who entered it |
| is_active    | Soft delete: events are never deleted |

### Relationships

* Belongs to one AcademicYear.
* Many-to-many with Branch, Grade and Bell (scope).
* Has many holiday SchoolSessions (`sessions`).

### Constraints

* `calendar_event_end_after_start`: `end_date >= start_date`.
* Index `calendar_event_range_idx` on `(academic_year, is_active, start_date, end_date)`.

Rules, sync and admin: [apps/academic_calendar.md](apps/academic_calendar.md).

---

## SessionContent

Stores educational content of a session.

### Purpose

Records what happened during a lesson.

### Key Fields

| Field    | Description          |
| -------- | -------------------- |
| title    | Session title        |
| content  | Teaching content     |
| activity | Classroom activities |
| homework | Assigned homework    |
| notes    | Additional notes     |

### Relationships

* One-to-One with SchoolSession.

---

# Student Management

## StudentProfile

Stores student-specific information.

### Purpose

Extends User with educational data.

### Key Fields

| Field           | Description        |
| --------------- | ------------------ |
| student_code    | Student identifier |
| enrollment_date | Enrollment date    |
| status          | Student status     |

### Relationships

* One-to-One with User.
* Placed in a class each academic year through StudentEnrollment.

## StudentEnrollment

A student in a class for one academic year (the table above lists `enrollment_date` and `status` under StudentProfile; in the code they are here).

### Key Fields

| Field           | Description |
| --------------- | ----------- |
| student         | StudentProfile |
| academic_year   | Set from the class on save; unique per student |
| school_class    | The class |
| enrollment_date | Jalali date |
| status          | `active`, `transferred`, `graduated`, `withdrawn` |

### Relationships

* Attendance records (daily and archived) belong to an enrollment, never directly to a student.

---

# Attendance

Attendance is taken **once a day per class by the grade supporter** from `ATTENDANCE_DAILY_START_DATE` (1 Aban 1405) on; before that the teacher took it in every session, and those rows are an archive. Every reader goes through `attendance.services`, which reads the archive for dates before the cutoff and the daily sheets from it on. Details: `docs/apps/attendance.md`.

## DailyAttendanceSheet

The attendance of one class on one day.

| Field        | Description |
| ------------ | ----------- |
| school_class | The class |
| date         | Jalali date |
| taken_by     | User who first saved it |
| created_at   | When |

### Constraints

* `unique_daily_attendance_sheet_per_class_day`: one sheet per `(school_class, date)`.
* A new sheet only on a day the class's timetable has an open lesson, from the cutoff up to today (`attendance.services.day_error`).

## DailyAttendance

One student on a sheet.

| Field              | Description |
| ------------------ | ----------- |
| sheet              | The sheet (reverse name `records`) |
| student_enrollment | The student (an enrollment of the sheet's class) |
| status             | `present` (default), `absent`, `late`, `excused` |
| description        | Optional note |
| updated_by         | Who changed it after the sheet was first taken (nullable) |
| updated_at         | Last change |

### Constraints

* `unique_daily_attendance_per_sheet`: one record per `(sheet, student_enrollment)`.

## SessionAttendance (archive)

The teacher's per-session attendance, the former `Attendance` model. Table name unchanged (`attendance_attendance`), every row kept, **read-only** in the app; records dated on or after the cutoff are ignored.

| Field              | Description |
| ------------------ | ----------- |
| session            | SchoolSession (never a holiday session) |
| student_enrollment | The student (an enrollment of the session's class) |
| status             | `present`, `absent`, `late` |
| description        | Optional note |
| created_at         | When |

### Constraints

* `unique_attendance_per_session`: one record per `(session, student_enrollment)`.

---

# Supervision

## SupervisorProfile

Represents a supervisor (پشتیبان).

### Key Fields

| Field  | Description                          |
| ------ | ------------------------------------ |
| user   | One-to-one with User                 |
| branch | Branch the supervisor works in       |
| grade  | Grade the supervisor oversees        |

## SupervisorClass

Assigns a SchoolClass to a supervisor.

### Rules

* Unique per supervisor and class.
* The class must belong to the supervisor's grade and branch.

### Relationships

* Belongs to one SupervisorProfile.
* Belongs to one SchoolClass.
* Defines everything a supervisor may see (see `docs/apps/supervisor.md`).

---

# Public Website: Contact Page

The `website` app's other tables (site settings, menus, landing page) are
page content and documented in `docs/apps/website.md`. The contact page's
tables are listed here because two of them touch the school domain or hold
visitor data.

## ContactLocation

One branch's address block on the contact page.

### Key Fields

| Field | Description |
| --- | --- |
| page | The `ContactPage` singleton |
| branch | Optional `school.Branch` (`SET_NULL`); its name, address and phone are shown unless overridden |
| title_override, address_override | Win over the branch's values when filled in |
| hours | Free-text working hours |
| map_image, neshan_url, balad_url, google_maps_url | Static map picture and the map apps' share links |

### Relationships

* Belongs to one ContactPage; optionally to one Branch.
* Has many ContactChannels (CASCADE).
* Only locations of active branches (or with no branch) are shown.

## ContactChannel / ContactTopic

A phone, mobile or email (school-wide, or under one ContactLocation), and
the topics offered in the form. Both are ordered, soft-deactivated items of
the ContactPage.

## ContactMessage

A message sent from the public contact form.

### Key Fields

| Field | Description |
| --- | --- |
| name, mobile | Sender; mobile normalised to `09xxxxxxxxx` |
| topic, location | Copied as text, so the record survives renaming or deleting either |
| message | The text (10–2000 characters) |
| ip_hash | HMAC-SHA256 of the client IP keyed with `SECRET_KEY`; the raw IP is never stored |
| created_at | Jalali date and time sent |
| is_handled | «پیگیری شد», the only field staff can change |

### Rules

* Indexes on `(ip_hash, created_at)` and `(mobile, created_at)` serve the rate limit (ADR-024).
* No foreign keys: messages are independent records.

---

# Public Website: About Page

`AboutPage` is a singleton (texts and one switch per section) with six
ordered, soft-deactivated inlines: `AboutMilestone` (year as typed, title,
text), `AboutValue` (`related_name="belief_values"`), `AboutHighlight`
(image with a bundled `static_fallback`), `AboutFact` (value as typed,
label), `AboutPerson` and `AboutPhoto` (required image, alt, caption). All of
it is editorial content entered in the admin; nothing is computed from
school data (ADR-025). The page's branches are the `ContactLocation` rows
above; no address is stored here.

## AboutPerson

A leader or office colleague shown on the about page («همکاران ما»).

### Key Fields

| Field | Description |
| --- | --- |
| page | The `AboutPage` singleton |
| staff | Optional `staff.Staff` (`SET_NULL`); the user's first and last name are shown unless `name_override` is filled in (never the username) |
| name_override | Wins over the account's name |
| role | Typed by the admin (e.g. «مدیر مدرسه»); never derived |
| photo_override | The only photo ever published; the account's avatar is never used. Without it, the name's first letter is shown |
| bio | One short line |

### Relationships

* Belongs to one AboutPage; optionally to one Staff.
* Rows whose linked Staff is inactive are not shown.

---

# Public Website: Teachers Page

`TeachersPage` is a singleton (intro, list labels, closing call to action,
one switch each) with `TeacherGroup` rows (title, order, `is_active`) as its
inline. The teachers themselves are `LandingTeacher` rows: one list shared
by the landing page's teachers row and the «معلمان» page (`/teachers/`).
Everything is editorial (ADR-025).

## LandingTeacher

A teacher on the public site. Not a child of `LandingPage` any more (its
`page` column was dropped in `website.0011`).

### Key Fields

| Field | Description |
| --- | --- |
| teacher | Optional `staff.TeacherProfile` (`SET_NULL`); the user's first and last name (never the username) and `field_of_study` are the only fallbacks |
| name_override, specialty_override | Win over the account's name and the profile's field of study |
| photo_override | The only photo ever published (never the account avatar); re-encoded on upload without metadata. Without it, the name's first letter |
| group | Optional `TeacherGroup` (`SET_NULL`): the section and filter on the teachers page |
| on_teachers_page | Shown on `/teachers/` (default off) |
| on_home | Shown in the landing page's row (default off; rows that existed before `website.0009` were set on) |
| is_active | Master switch: off hides the card everywhere |
| experience, education, quote, bio | Typed text, shown as typed; never read from the staff record |
| slug | Unique, generated from the name on first save, editable; the card's anchor (`/teachers/#<slug>`) |

### Relationships

* Optionally to one TeacherProfile and one TeacherGroup.
* Rows whose linked Staff is inactive are not shown on either page; neither are rows of an inactive group on the teachers page.

---

# Blog

The `blog` app (ADR-026, `docs/apps/blog.md`). `BlogPage` is a singleton with the
blog's texts. Content is editorial (ADR-025); the only links into the school domain are
`BlogAuthor.user` and the optional `BlogAuthor.teacher_card`.

## BlogAuthor

A person the website admin lets write in the blog, with their public byline.

### Key Fields

| Field | Description |
| --- | --- |
| user | One-to-one `accounts.User`, `PROTECT`. New authors only from `BLOG_AUTHOR_ROLES` |
| display_name | Blank → the user's first and last name; never the username |
| slug | Unique, generated on first save |
| bio, photo | Public; the photo is re-encoded without metadata. Fallbacks: the linked teacher card's bio and photo; never the account avatar |
| teacher_card | Optional `website.LandingTeacher` (`SET_NULL`) |
| show_profile | Author page and byline link |
| is_active | «اجازه نوشتن» |

### Relationships

* Sections through `AuthorSection` (`author`, `section`, `granted_by` → User `SET_NULL`, `granted_at`; unique per author and section).
* Writes `Post` rows (`PROTECT`).

## Section, Category, Tag

* `Section`: title, unique Unicode slug, description, `paper` (a fixed colour choice), order, `is_active`. An inactive section hides its posts.
* `Category`: belongs to a section (`CASCADE`); slug unique per section; `is_active`.
* `Tag`: `name`, unique `key` (the name folded for spelling: ZWNJ, spaces, ي/ك…), unique slug, `is_active`.

## Post

### Key Fields

| Field | Description |
| --- | --- |
| section, category | `PROTECT`; the category must be in the section |
| author | `BlogAuthor`, `PROTECT` |
| title, slug | The slug is unique and Unicode |
| excerpt, body | `body` is sanitized HTML (allow-list, ADR-026) |
| body_text, search_text, toc, reading_minutes | Derived on save |
| cover, cover_alt | Re-encoded cover; alt required with a cover |
| status | draft / submitted / published / archived |
| published_at | Required when published (check constraint `blog_published_post_has_date`); a future value means scheduled |
| submitted_at, privacy_ack_at, reviewed_by, reviewed_at, review_note | Workflow stamps |
| is_featured, meta_title, meta_description, content_updated_at | |

### Relationships

* Many-to-many `Tag`.
* `PostImage` rows (`CASCADE`): images inside the body, with `width`, `height` and `uploaded_by`.
* Indexes `(status, published_at)`, `(section, status, published_at)`, `(author, status)`.
* Public = published, `published_at <= now`, section active (`Post.objects.public()`).

---

# Online Classes and Announcements

The rules are in `docs/apps/online_classes.md`, ADR-027 to ADR-030. `OnlineEvent`, `OnlineSeries` and `Announcement` share the abstract `AudienceTargets`: `is_whole_school` and the M2Ms `branches`, `grades`, `classes`, `students`, `groups` (Phase 2), `excluded_students` (each with its own table, e.g. `online_classes_onlineevent_branches`). Nothing selected means nobody. Moments are saved in UTC. `OnlineEvent` and `OnlineSeries` also share the abstract `EventDetails` (title, type, subject, class subject, description, access mode, link, leads, created and updated by).

## OnlinePlatform

`name` (unique), `logo`, `color`, `join_help`, `support_contact`, `support_url`, `allowed_domains` (one per line), `is_active`, timestamps.

## OnlineEvent

### Key Fields

| Field | Description |
| --- | --- |
| title, event_type, description | `class`, `exam`, `meeting` or `other` |
| platform | Optional FK (`PROTECT`); required by the form for shared and personal events |
| subject, class_subject | Optional FKs (`PROTECT`); setting `class_subject` fills `subject` |
| start_at, end_at | Jalali datetimes; `online_event_end_after_start` |
| status, status_note | `scheduled`, `cancelled` or `postponed`; the note is required for the last two |
| access_mode, join_url | `shared`, `personal` or `info` |
| join_lead_minutes | Optional override of `ONLINE_JOIN_LEAD_MINUTES` |
| credentials_lead_hours | Default 0 = the join window; at most 168; personal events only |
| is_active | The soft delete; there is no hard delete in the admin |
| created_by, updated_by | `SET_NULL` |
| series, occurrence_date | Phase 2: the weekly series (`PROTECT`) that made this occurrence, and its date; unique together when `series` is set (`unique_online_occurrence_per_series_date`) |
| detached | Phase 2: edited on its own; the series no longer changes it |
| status_by_hand | Phase 2: the status was set by hand; closure syncs leave it alone |
| closure | Phase 2: the `CalendarEvent` (`SET_NULL`) that cancelled it |

Index `online_event_window_idx` on `(is_active, start_at, end_at)`.

## OnlineSeries (Phase 2)

A weekly class: the `EventDetails` fields, the audience, `platform` (`PROTECT`), `weekdays` (digits 0–6, Saturday = 0), `start_time`, `end_time`, `start_date`, `end_date` (Jalali), `academic_year` (`PROTECT`, set from the range), `cancel_on_unplanned`, `is_active`, timestamps. Constraints: `online_series_end_after_start_time`, `online_series_range_in_order`. Never deleted.

## StudentGroup (Phase 2)

`name`, `branch` (`PROTECT`), `academic_year`, `members` (M2M to `StudentProfile`), `description`, `is_active`, `created_by`, timestamps. Constraint: `unique_student_group_name_per_branch_year` on `(academic_year, branch, name)`.

## OnlineEventChange (Phase 2)

`event` (`CASCADE`), `kind` (`time`, `link`, `status`, `access`), `student` (`CASCADE`, set only for `access`), `source` (`admin`, `series`, `calendar`), `changed_by` (`SET_NULL`), `changed_at`, `old_value`, `new_value` (links and secrets only as `••••••`). Index `online_change_event_idx` on `(event, changed_at)`.

## OnlineEventSeen (Phase 2)

`event`, `student` (both `CASCADE`), `last_seen_at`. Constraint: `unique_online_seen_per_student`.

## OnlineEventOpen (Phase 2)

`event`, `student` (both `CASCADE`), `first_opened_at`, `last_opened_at`, `count`. Constraint: `unique_online_open_per_student`. Permission: `view_open_report` (also covers the acknowledgement report).

## OnlineEventLink (Phase 3)

A recording or the «کارنامه» of a held event. `event` (`CASCADE`), `kind` (`recording`, `results`), `title`, `url`, `available_until` (Jalali date, nullable), `created_by`, `updated_by` (`SET_NULL`), timestamps. Constraints: `unique_online_results_per_event` (one `results` row per event), `online_link_until_is_recording`. No permissions of its own.

## AnnouncementAck (Phase 2)

`announcement`, `student` (both `CASCADE`), `acknowledged_at`. Constraint: `unique_ack_per_student`.

## OnlineEventAccess

One student's way into one event or one weekly series. `event` (`CASCADE`, nullable since Phase 2), `series` (`CASCADE`, Phase 2), `student` (`CASCADE`), `url_encrypted`, `username`, `password_encrypted`, `access_code_encrypted`, `note`, `cleared_at` (Phase 3), `updated_by`, timestamps. The three `*_encrypted` columns hold Fernet tokens. Constraints: `online_access_has_one_owner` (exactly one of `event` and `series`), `unique_online_access_per_student` on `(event, student)` when `event` is set, `unique_online_series_access_per_student` on `(series, student)` when `series` is set, and `online_access_has_a_way_in` (either `cleared_at` is null and not all four of link, username, password and code are empty, or `cleared_at` is set and all four and the note are empty). Permission: `view_access_secret`.

## Announcement

`title`, `body` (plain text), `image`, `image_mobile`, `button_label`, `button_url`, `level` (`info`, `important`, `urgent`), `visible_from`, `visible_until`, `priority`, `is_pinned`, `is_dismissible`, `requires_ack` (Phase 2), `event` (optional), `is_active`, `created_by`, `updated_by`, timestamps. Constraints: `announcement_until_after_from`, `announcement_button_label_and_url`. Index `announcement_window_idx` on `(is_active, visible_from, visible_until)`.

## AnnouncementDismissal

`announcement` (`CASCADE`), `student` (`CASCADE`), `dismissed_at`. Constraint: `unique_dismissal_per_student`.

---

# Design Decisions

## Why ClassSubject Exists

Instead of directly connecting:

```text
SchoolClass → Subject
```

the system introduces:

```text
SchoolClass → ClassSubject ← Teacher
```

This allows:

* Multiple teachers per grade
* Independent schedules
* Session tracking
* Subject-level reporting

---

## Why SessionContent Is Separate

Session metadata and educational content are separated.

```text
SchoolSession
    ↓
SessionContent
```

Benefits:

* Cleaner design
* Easier future extensions
* Better reporting capabilities

---

# Future Expansion

The database architecture is designed to support future modules:

* Student Assessment
* Parent Portal
* Messaging System
* Financial Management
* School Announcements
* Advanced Analytics


