"""
«تقویم» (Phase 3, Part B, D11-D13): a month of the student's events and of
their class's closures. It shows what the tabs and the archive hold, links to
the right card, gives away no way in, and clears no mark.
"""

import re
from datetime import timedelta
from html import unescape

import jdatetime
from django.conf import settings
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from academic_calendar.models import CalendarEvent
from accounts.models import User
from core.testing import make_academic_year, make_bell, make_calendar_event, make_enrollment, make_school_class, make_user
from online_classes.models import AnnouncementDismissal, OnlineEvent, OnlineEventSeen
from online_classes.models.event import Tab
from online_classes.series import sync_series
from online_classes.testing import NOW, make_access, make_announcement, make_event, make_group, make_link, make_series
from student.models.student_enrollment import StudentEnrollment

from .test_archive import ARCHIVE, ago
from .test_student_pages import ClockMixin, DASHBOARD, ONLINE

CALENDAR = reverse("online_classes:calendar")
Status = OnlineEvent.Status
UNPLANNED = CalendarEvent.EventType.UNPLANNED_CLOSURE
STILL_ON = "مدرسه تعطیل است؛ این کلاس آنلاین برگزار می‌شود"
PARTLY = "بخشی از روز تعطیل است"


def J(month, day, year=1405):
    return jdatetime.date(year, month, day)


def at(month, day, hour=10, minute=0, year=1405, **length):
    """A one-hour event (or ``length``) starting at a Jalali date and Tehran hour."""

    day = J(month, day, year).togregorian()
    start = timezone.make_aware(timezone.datetime(day.year, day.month, day.day, hour, minute))
    return {"start_at": start, "end_at": start + timedelta(**(length or {"hours": 1}))}


class CalendarMixin(ClockMixin):
    def get(self, month=None):
        return self.client.get(CALENDAR, {"month": month} if month else {})

    def day(self, month, day, year=1405):
        days = self.get(f"{year}-{month:02}").context["days"]
        return next(item for item in days if item.date == J(month, day, year))

    def titles(self, month=None):
        """``{day: [titles]}`` of the days with events."""

        return {d.date.day: [i.event.title for i in d.items] for d in self.get(month).context["days"] if d.items}

    def shown(self):
        """The ids of every event the calendar has, all months together."""

        found, page = set(), self.get()
        while page.context["previous_month"]:
            page = self.get(page.context["previous_month"][0])
        while True:
            found |= {i.event.pk for d in page.context["days"] for i in d.items}
            found |= {i.event.pk for i in page.context["undated"]}
            if not page.context["next_month"]:
                return found
            page = self.get(page.context["next_month"][0])


class MonthTests(CalendarMixin, TestCase):
    def test_opens_on_this_month_with_all_its_days(self):
        page = self.get()
        self.assertEqual((page.status_code, page.context["month"], page.context["month_label"]), (200, "1405-08", "آبان ۱۴۰۵"))
        days = page.context["days"]
        self.assertEqual((len(days), days[0].date, days[-1].date), (30, J(8, 1), J(8, 30)))
        self.assertEqual([d.date.day for d in days if d.is_today], [12])
        self.assertEqual((days[0].weekday, days[0].column), ("جمعه", 7))

    def test_the_length_of_every_month(self):
        self.year.end_date = J(6, 31, 1406)
        self.year.save()
        lengths = {month: len(self.get(month).context["days"]) for month in ("1405-07", "1405-12", "1406-01", "1406-06")}
        self.assertEqual(lengths, {"1405-07": 30, "1405-12": 29, "1406-01": 31, "1406-06": 31})

    def test_months_stay_within_the_year(self):
        self.year.end_date = J(3, 31, 1406)
        self.year.save()
        self.assertIsNone(self.get("1405-07").context["previous_month"])
        self.assertIsNone(self.get("1406-03").context["next_month"])
        self.assertEqual(self.get("1405-12").context["next_month"], ("1406-01", "فروردین ۱۴۰۶"))
        for month in ("1405-06", "1406-04", "1405-13", "1405-8", "1405-00", "۱۴۰۵-۰۸", "nonsense", "1405-08-01"):
            with self.subTest(month):
                self.assertEqual(self.get(month).status_code, 404)

    def test_reaches_this_month_after_the_years_end(self):
        self.year.end_date = J(3, 31, 1406)
        self.year.save()
        self.at(at(5, 10, year=1406)["start_at"])
        self.client.force_login(self.student.user)  # the session has expired by then
        page = self.get()
        self.assertEqual((page.context["month"], page.context["next_month"]), ("1406-05", None))

    def test_in_the_first_days_of_a_year_the_past_tabs_events_are_reached(self):
        self.at(at(7, 5)["start_at"])
        event = make_event(**at(6, 30))
        self.assertIn(event.pk, {card.event.pk for card in self.page("past").context["cards"]})
        self.assertEqual(self.titles("1405-06"), {30: [event.title]})

    def test_midnight_belongs_to_the_day_that_starts(self):
        make_event(title="نیمه‌شب", **at(8, 20, 0))
        make_event(title="آخر شب", **at(8, 19, 23))
        make_event(title="از نیمه‌شب گذشته", **at(8, 21, 23, 30))
        make_event(title="اول آذر", **at(9, 1, 0))
        self.assertEqual(self.titles(), {19: ["آخر شب"], 20: ["نیمه‌شب"], 21: ["از نیمه‌شب گذشته"]})
        self.assertEqual(self.titles("1405-09"), {1: ["اول آذر"]})
        self.assertEqual(self.day(8, 19).items[0].times, "۲۳:۰۰ تا ۰۰:۰۰")
        self.assertIn("۲۲ آبان", self.day(8, 21).items[0].times)

    def test_an_empty_month_says_so(self):
        self.assertContains(self.get(), "در آبان ۱۴۰۵ برنامه یا تعطیلی‌ای ثبت نشده است")
        make_event()
        self.assertNotContains(self.get(), "ثبت نشده است")

    def test_students_only_and_without_an_enrolment(self):
        StudentEnrollment.objects.filter(student=self.student).delete()
        self.assertContains(self.get(), "ثبت‌نام فعالی برای این سال پیدا نشد")
        self.assertEqual(self.client.post(CALENDAR).status_code, 200, "reads only, whatever the method")
        for role in (User.Roles.TEACHER, User.Roles.SUPERVISOR, User.Roles.DIRECTOR):
            self.client.force_login(make_user(role))
            self.assertEqual(self.get().status_code, 302)
        self.client.logout()
        self.assertEqual(self.get().status_code, 302)


class SameRulesTests(CalendarMixin, TestCase):
    """The calendar holds what the tabs and the archive hold, no more and no less."""

    def test_the_same_events_as_the_tabs_and_the_archive(self):
        audiences = (
            {"classes": [self.class_a1]}, {"classes": [self.class_a2]}, {"students": [self.student]}, {},
            {"classes": [self.class_a1], "excluded_students": [self.student]}, {"branches": [self.branch_b]},
            {"grades": [self.grade_1]}, {"groups": [make_group(self.branch_a, self.year, [self.student])]},
        )
        times = (at(7, 3), at(7, 20), at(8, 5), at(8, 12, 9, 30), at(8, 12, 18), at(8, 25), at(11, 1), at(6, 1))
        for targets in audiences:
            for when in times:
                for fields in ({}, {"status": Status.CANCELLED}, {"status": Status.POSTPONED}, {"is_active": False}):
                    make_event(targets, access_mode="info", **when, **fields)
        elsewhere = {card.event.pk for tab in Tab.values for card in self.page(tab).context["cards"]}
        number = 1
        while number:
            page = self.client.get(ARCHIVE, {"page": number})
            elsewhere |= {card.event.pk for card in page.context["cards"]}
            number = number + 1 if page.context["next_url"] else None
        self.assertGreater(len(elsewhere), 50)
        self.assertEqual(self.shown(), elsewhere)

    def test_last_years_events_are_not_shown(self):
        old = make_academic_year(start_date=J(7, 1, 1404), end_date=J(3, 31, 1405), is_current=False)
        make_enrollment(self.student, make_school_class(self.branch_a, self.grade_1, old))
        make_event({"grades": [self.grade_1]}, **at(2, 10))
        self.assertEqual(self.get("1405-02").status_code, 404)
        self.assertEqual(self.shown(), set())

    def test_a_student_who_changed_class(self):
        before, after = make_event({"classes": [self.class_a1]}), make_event({"classes": [self.class_a2]})
        self.assertEqual(self.shown(), {before.pk})
        StudentEnrollment.objects.filter(student=self.student).update(school_class=self.class_a2)
        self.assertEqual(self.shown(), {after.pk})

    def test_statuses(self):
        make_event(title="لغوشده", status=Status.CANCELLED, status_note="بیماری", **at(8, 20))
        make_event(title="عقب‌افتاده", status=Status.POSTPONED, **at(8, 21))
        make_event(title="زنده", **at(8, 12, 9, 30))
        for month in (None, "1405-10"):
            page = self.get(month)
            self.assertEqual([item.event.title for item in page.context["undated"]], ["عقب‌افتاده"])
            self.assertContains(page, "به تعویق افتاد")
        page = self.get()
        self.assertEqual(self.titles(), {12: ["زنده"], 20: ["لغوشده"]})
        self.assertContains(page, "لغو شد")
        self.assertContains(page, "در حال برگزاری")


class LinkTests(CalendarMixin, TestCase):
    """Every event leads to a page that really has its card."""

    def entries(self, page):
        """``{event id: url}`` of the entries in the HTML."""

        found = re.findall(r'href="([^"]+)#event-(\d+)"', page.content.decode())
        return {int(pk): unescape(url) for url, pk in found}

    def assert_all_open(self, month, expected):
        entries = self.entries(self.get(month))
        self.assertEqual(set(entries), {event.pk for event in expected})
        for pk, url in entries.items():
            with self.subTest(url=url):
                self.assertContains(self.client.get(url), f'id="event-{pk}"', count=1)
        return entries

    def test_the_tabs(self):
        moments = {
            "today": ago(hours=-1), "upcoming": at(8, 25), "past": ago(hours=2),
        }
        events = {tab: make_event(**when) for tab, when in moments.items()}
        events["late"] = make_event(status=Status.CANCELLED, **at(8, 13, 0))
        postponed = make_event(status=Status.POSTPONED, **at(7, 5))
        entries = self.assert_all_open("1405-08", [*events.values(), postponed])
        for tab in moments:
            self.assertEqual(entries[events[tab].pk], f"{ONLINE}?tab={tab}")
        self.assertEqual(entries[postponed.pk], f"{ONLINE}?tab=upcoming")

    def test_the_edge_of_the_past_tab(self):
        limit = timedelta(days=settings.ONLINE_PAST_DAYS)
        inside, outside = make_event(**ago(seconds=limit.total_seconds() - 1)), make_event(**ago(seconds=limit.total_seconds()))
        entries = {**self.entries(self.get("1405-07")), **self.entries(self.get("1405-08"))}
        self.assertEqual(entries[inside.pk], f"{ONLINE}?tab=past")
        self.assertIn(ARCHIVE, entries[outside.pk])
        for pk, url in entries.items():
            self.assertContains(self.client.get(url), f'id="event-{pk}"')

    def test_the_archives_right_page(self):
        self.at(at(9, 10)["start_at"])
        # 45 in one month, several with the same end, some still on «گذشته»; other months must not shift the pages.
        mehr = [make_event(access_mode="info", **at(7, 1 + n // 3, 8)) for n in range(6)]
        aban = [
            make_event(access_mode="info", status=Status.CANCELLED if n % 5 == 0 else Status.SCHEDULED, **at(8, 1 + n // 2, 8))
            for n in range(45)
        ]
        make_event(status=Status.POSTPONED, access_mode="info", is_active=False, **at(8, 3))
        make_event({"classes": [self.class_a2]}, access_mode="info", **at(8, 3))
        entries = self.assert_all_open("1405-08", aban)
        self.assertEqual({url.split("page=")[1] for url in entries.values() if "page=" in url}, {"1", "2", "3"})
        self.assert_all_open("1405-07", mehr)


class ClosureTests(CalendarMixin, TestCase):
    # 1405/08/16 is a Saturday.
    def close(self, start=16, end=None, **fields):
        return make_calendar_event(self.year, J(8, start), J(8, end or start), **fields)

    def closed(self):
        return {d.date.day: d.closure.title for d in self.get().context["days"] if d.closure}

    def test_official_and_unplanned_in_words(self):
        self.close(16, title="شهادت")
        self.close(17, title="برف", event_type=UNPLANNED)
        self.assertEqual(self.closed(), {16: "شهادت", 17: "برف"})
        page = self.get()
        self.assertContains(page, "<strong>تعطیل رسمی</strong>: شهادت")
        self.assertContains(page, "<strong>تعطیلی غیرمنتظره</strong>: برف")

    def test_only_the_students_own_class(self):
        self.close(16, title="شعبه", branches=[self.branch_a])
        self.close(17, title="پایه", grades=[self.grade_1])
        self.close(18, title="شعبه‌ی دیگر", branches=[self.branch_b])
        self.close(19, title="پایه‌ی دیگر", grades=[self.grade_2])
        self.close(20, title="پایه‌ی دیگر همین شعبه", branches=[self.branch_a], grades=[self.grade_2])
        self.close(23, title="غیرفعال", is_active=False)
        other = make_academic_year(start_date=J(7, 1), is_current=False)
        make_calendar_event(other, J(8, 24), title="سال دیگر")
        self.assertEqual(self.closed(), {16: "شعبه", 17: "پایه"})
        self.assertNotContains(self.get(), "دیگر")

    def test_a_range_skips_thursday_and_friday(self):
        self.close(18, 24, title="چند روز")
        self.assertEqual(set(self.closed()), {18, 19, 20, 23, 24})

    def test_part_of_a_day(self):
        self.close(16, title="زنگ آخر", bells=[make_bell(4)])
        self.close(17, title="زنگ آخر شعبه‌ی دیگر", bells=[make_bell(5)], branches=[self.branch_b])
        make_event(**at(8, 16, 17))
        self.assertEqual(self.closed(), {})
        page = self.get()
        self.assertContains(page, PARTLY, count=1)
        self.assertNotContains(page, "شعبه‌ی دیگر")
        self.assertNotContains(page, "مدرسه تعطیل است")

    def test_a_class_still_on_says_so(self):
        self.close(16, title="آلودگی هوا", event_type=UNPLANNED)
        on = make_event(title="هنوز هست", **at(8, 16, 16))
        make_event(title="لغو", status=Status.CANCELLED, **at(8, 16, 17))
        make_event(title="روز دیگر", **at(8, 17, 16))
        make_event(title="حضوری", event_type="exam", access_mode="info", **at(8, 16, 18))
        notes = {i.event.title: i.closed_day_note for d in self.get().context["days"] for i in d.items}
        self.assertEqual(notes, {
            "هنوز هست": STILL_ON, "لغو": "", "روز دیگر": "", "حضوری": "مدرسه تعطیل است؛ این آزمون لغو نشده است",
        })
        self.assertContains(self.get(), STILL_ON, count=1)
        self.at(on.end + timedelta(hours=5))
        self.assertContains(self.get(), "مدرسه تعطیل بود؛ این کلاس آنلاین برگزار شد", count=1)

    def test_a_weekly_class_on_official_and_unplanned_closures(self):
        self.close(16, title="رسمی")
        self.close(18, title="برف", event_type=UNPLANNED)
        sync_series(make_series(self.year))
        items = {d.date.day: d.items[0] for d in self.get().context["days"] if d.items}
        self.assertEqual((items[16].card.status_label, items[16].closed_day_note), ("لغو شد", ""))
        self.assertEqual((items[18].card.status_label, items[18].closed_day_note), ("به‌زودی", STILL_ON))


class NothingLeaksTests(CalendarMixin, TestCase):
    SECRETS = ("private-room", "personal-room", "private-file", "family-user", "pw-secret", "code-secret", "row-note", "help-text", "https://")

    def test_no_way_in(self):
        shared = make_event(join_url="https://meet.example/private-room", description="help-text https://x.example")
        personal = make_event(access_mode="personal", join_url="", **at(8, 12, 10, 5))
        make_access(personal, self.student, url="https://meet.example/personal-room", username="family-user",
                    password="pw-secret", access_code="code-secret", note="row-note")
        held = make_event(join_url="https://meet.example/private-room", **ago(hours=2))
        make_link(held, url="https://files.example/private-file")
        self.assertContains(self.page("today"), "pw-secret", msg_prefix="shown on its card right now")
        page = self.get()
        self.assertEqual(sum(len(day.items) for day in page.context["days"]), 3)
        body = page.content.decode()
        main = body[body.index("<main"):body.index("</main>")]
        for text in self.SECRETS:
            self.assertNotIn(text, main)
        for event in (shared, personal, held):
            self.assertNotIn(reverse("online_classes:join", args=[event.pk]), main)
        self.assertIn("no-store", page["Cache-Control"])

    def test_marks_are_shown_and_not_cleared(self):
        event = make_event(**at(8, 25))
        for _ in range(2):
            self.assertContains(self.get(), "جدید", msg_prefix="opening the calendar twice")
        self.assertFalse(OnlineEventSeen.objects.exists())
        self.page("upcoming")
        self.assertTrue(OnlineEventSeen.objects.filter(event=event).exists())
        self.assertNotContains(self.get(), "online-mark")


class AnnouncementMarkTests(CalendarMixin, TestCase):
    MARK = "اطلاعیه دارد"

    def assert_mark(self, shown, message=None):
        self.assertContains(self.get(), self.MARK, count=int(shown), msg_prefix=message or "")

    def test_only_when_the_dashboard_shows_it_now(self):
        event = make_event(**at(8, 20))
        self.assert_mark(False)
        banner = make_announcement(event=event, title="درباره‌ی آزمون")
        self.assert_mark(True)
        self.assertContains(self.client.get(DASHBOARD), "درباره‌ی آزمون")
        for change in (
            {"is_active": False}, {"visible_from": NOW + timedelta(hours=1)}, {"visible_until": NOW - timedelta(hours=1)},
            {"is_whole_school": False},
        ):
            before = {name: getattr(banner, name) for name in change}
            for name, value in change.items():
                setattr(banner, name, value)
            banner.save()
            self.assert_mark(False, str(change))
            for name, value in before.items():
                setattr(banner, name, value)
            banner.save()
        self.assert_mark(True)
        AnnouncementDismissal.objects.create(announcement=banner, student=self.student)
        self.assert_mark(False, "closed by this student")

    def test_not_beyond_the_dashboards_limit(self):
        make_announcement(event=make_event(**at(8, 20)))
        for _ in range(settings.ANNOUNCEMENT_MAX_VISIBLE):
            make_announcement(level="urgent")
        self.assert_mark(False)


class QueryCountTests(CalendarMixin, TestCase):
    def count(self, month=None):
        with CaptureQueriesContext(connection) as queries:
            self.assertEqual(self.get(month).status_code, 200)
        return len(queries)

    def test_fixed_whatever_the_month_holds(self):
        make_event(**at(8, 20))
        make_calendar_event(self.year, J(8, 16))
        self.count()
        few = self.count()
        sync_series(make_series(self.year, start_date=J(7, 1), end_date=J(3, 30, 1406), weekdays="01234"))
        for hour in range(8, 18):
            event = make_event(**at(8, 20, hour))
            make_announcement(event=event)
        personal = make_event(access_mode="personal", join_url="")
        make_access(personal, self.student, password="pw-secret")
        for number, day in enumerate((17, 18, 19), start=1):
            make_calendar_event(self.year, J(8, day), branches=[self.branch_a], bells=[make_bell(number)])
        self.assertEqual(self.count(), few)
        self.assertEqual(self.count("1405-07"), few - 3, "no closure, so no scopes to read")
        self.assertEqual(few, 19)
