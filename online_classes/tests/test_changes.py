"""
What changed, for the students who should notice (Phase 2, §3): the change
log (D9), «جدید» / «تغییر کرد» (D10), the sidebar badge (D11) and the urgent
banner offer (D12).
"""

from datetime import time, timedelta
from io import StringIO

from django.contrib.auth.models import AnonymousUser, Permission
from django.core.management import call_command
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from academic_calendar import services as calendar
from academic_calendar.models import CalendarEvent
from core.moments import format_jalali_datetime, to_utc
from online_classes import changes, selectors
from online_classes.context_processors import unseen
from online_classes.models import Announcement, OnlineEvent, OnlineEventChange, OnlineEventSeen, OnlineSeries
from online_classes.models.event import Tab
from online_classes.series import sync_series
from online_classes.testing import NOW, make_access, make_event, make_series

from .test_admin import AdminBase, change
from .test_series import jdate
from .test_student_pages import ClockMixin as StudentClock

Kind = OnlineEventChange.Kind
PERSONAL = OnlineEvent.AccessMode.PERSONAL
ONLINE = reverse("online_classes:online")
DASHBOARD = reverse("student:dashboard")


class EventPostMixin:
    def make(self, **fields):
        fields.setdefault("title", "کلاس")
        fields.setdefault("platform", self.platform)
        return make_event({"classes": [self.class_a1]}, **fields)

    def post(self, event, **overrides):
        data = self.event_data(classes=[self.class_a1.pk], access_mode=event.access_mode, join_url=event.join_url)
        data.update(start_at=format_jalali_datetime(event.start), end_at=format_jalali_datetime(event.end))
        data.update(overrides)
        return self.client.post(change(event.pk), data)


class ChangeLogTests(AdminBase, EventPostMixin, TestCase):
    def test_a_time_change_is_recorded_old_to_new(self):
        event = self.make()
        later = NOW + timedelta(hours=3)
        self.assertEqual(self.post(event, start_at=format_jalali_datetime(later), end_at=format_jalali_datetime(later + timedelta(hours=1))).status_code, 302)
        entry = event.changes.get()
        self.assertEqual(entry.kind, Kind.TIME)
        self.assertEqual((entry.changed_by, entry.source, entry.student), (self.superuser, "admin", None))
        self.assertIn("۱۱:۰۰", entry.old_value)
        self.assertIn("۱۳:۰۰", entry.new_value)

    def test_a_link_is_never_stored(self):
        event = self.make()
        self.post(event, join_url="https://example.com/new-secret-room")
        entry = event.changes.get()
        self.assertEqual((entry.kind, entry.old_value, entry.new_value), (Kind.LINK, changes.MASK, changes.MASK))
        page = self.client.get(change(event.pk))
        self.assertContains(page, "تغییرات اخیر")
        self.assertNotContains(page, "example.com/room<")

    def test_a_status_change_keeps_its_note(self):
        event = self.make()
        self.post(event, status="cancelled", status_note="معلم بیمار است")
        entry = event.changes.get()
        self.assertEqual(entry.kind, Kind.STATUS)
        self.assertEqual((entry.old_value, entry.new_value), ("طبق برنامه", "لغو شده: معلم بیمار است"))

    def test_other_edits_are_not_changes(self):
        event = self.make()
        self.post(event, title="عنوان تازه", description="توضیح")
        self.assertFalse(event.changes.exists())

    def test_personal_rows_are_recorded_for_their_student_only(self):
        event = self.make(access_mode=PERSONAL, join_url="")
        row = make_access(event, self.student_a1, username="u")
        url = reverse("admin:online_classes_onlineeventaccess_change", args=[row.pk])
        self.client.post(url, {"note": "فقط توضیح"})
        self.assertFalse(event.changes.exists(), "a note alone is not a change")
        self.client.post(url, {"password": "new-secret"})
        entry = event.changes.get()
        self.assertEqual((entry.kind, entry.student, entry.new_value), (Kind.ACCESS, self.student_a1, changes.MASK))
        self.assertFalse(OnlineEventChange.objects.filter(new_value__contains="new-secret").exists())

    def test_the_event_page_costs_the_same_with_many_changes(self):
        event = self.make()
        self.post(event, status="cancelled", status_note="x")

        def count():
            with CaptureQueriesContext(connection) as captured:
                self.assertEqual(self.client.get(change(event.pk)).status_code, 200)
            return len(captured)

        few = count()
        OnlineEventChange.objects.bulk_create(
            [OnlineEventChange(event=event, kind=Kind.TIME, changed_by=self.superuser) for _ in range(30)]
        )
        self.assertEqual(count(), few)


class SyncChangeTests(AdminBase, TestCase):
    def setUp(self):
        super().setUp()
        self.series = make_series(self.year, {"branches": [self.branch_a]}, access_mode=PERSONAL, join_url="")
        sync_series(self.series)

    def test_a_series_edit_is_recorded_as_the_series_with_no_user(self):
        self.series.start_time, self.series.end_time = time(17, 0), time(18, 0)
        self.series.save()
        sync_series(self.series)
        entries = OnlineEventChange.objects.filter(kind=Kind.TIME)
        self.assertEqual(entries.count(), 5)
        self.assertEqual(set(entries.values_list("source", "changed_by")), {("series", None)})

    def test_a_closure_is_recorded_as_the_calendar(self):
        calendar.create_closure(
            academic_year=self.year, title="تعطیل", start_date=jdate(16), event_type=CalendarEvent.EventType.OFFICIAL_HOLIDAY
        )
        entry = OnlineEventChange.objects.get()
        self.assertEqual((entry.kind, entry.source, entry.changed_by), (Kind.STATUS, "calendar", None))
        self.assertIn("تعطیل", entry.new_value)

    def test_a_series_row_is_recorded_where_it_is_used(self):
        first = self.series.occurrences.get(occurrence_date=jdate(16))
        detached = self.series.occurrences.get(occurrence_date=jdate(18))
        detached.detached = True
        detached.save()
        make_access(first, self.student_a1, username="own")
        row = make_access(self.series, self.student_a1, username="weekly")
        self.assertEqual(changes.record_access(row), 3, "five occurrences, minus the detached one and the one with its own row")
        recorded = set(OnlineEventChange.objects.filter(kind=Kind.ACCESS).values_list("event__occurrence_date", flat=True))
        self.assertEqual(recorded, {jdate(23), jdate(25), jdate(30)})
        self.assertEqual(set(OnlineEventChange.objects.values_list("student", flat=True)), {self.student_a1.pk})

    def test_a_series_import_records_in_a_fixed_number_of_queries(self):
        rows = [make_access(self.series, student, username="w") for student in (self.student_a1, self.student_a2)]
        with self.assertNumQueries(3):
            self.assertEqual(changes.record_access_many(rows), 10)

    def test_a_dry_run_of_the_command_records_nothing(self):
        OnlineSeries.objects.filter(pk=self.series.pk).update(start_time=time(17, 0), end_time=time(18, 0))
        call_command("sync_online_series", "--dry-run", stdout=StringIO())
        self.assertFalse(OnlineEventChange.objects.exists())
        call_command("sync_online_series", stdout=StringIO())
        self.assertEqual(OnlineEventChange.objects.count(), 5)


class MarkTests(StudentClock, TestCase):
    def marks_of(self, event, tab=Tab.TODAY):
        card = self.card(event, tab)
        return card.is_new, card.changed

    def test_a_new_event_is_new_until_its_page_is_seen(self):
        event = make_event()
        self.assertEqual(self.marks_of(event), (True, []))
        self.assertContains(self.page(), "online-mark--new")
        self.assertEqual(self.marks_of(event), (False, []))
        self.assertNotContains(self.page(), "online-mark")

    def test_new_only_within_the_setting(self):
        event = make_event()
        OnlineEvent.objects.filter(pk=event.pk).update(created_at=to_utc(NOW - timedelta(days=7)))
        self.assertTrue(self.marks_of(event)[0])
        OnlineEvent.objects.filter(pk=event.pk).update(created_at=to_utc(NOW - timedelta(days=7, seconds=1)))
        self.assertFalse(self.marks_of(event)[0])
        with override_settings(ONLINE_NEW_DAYS=8):
            self.assertTrue(self.marks_of(event)[0])

    def test_changes_since_the_last_view(self):
        event = make_event()
        self.page()
        OnlineEventChange.objects.create(event=event, kind=Kind.TIME, changed_at=NOW + timedelta(seconds=1))
        OnlineEventChange.objects.create(event=event, kind=Kind.STATUS, changed_at=NOW + timedelta(seconds=1))
        OnlineEventChange.objects.create(
            event=event, kind=Kind.ACCESS, student=self.student_a2, changed_at=NOW + timedelta(seconds=1)
        )
        self.at(NOW + timedelta(seconds=2))
        self.assertEqual(self.marks_of(event), (False, ["زمان", "وضعیت"]), "another student's row isn't theirs")
        self.assertContains(self.page(), "تغییر کرد: زمان، وضعیت")
        self.assertEqual(self.marks_of(event), (False, []))

    def test_a_change_to_their_own_row_is_shown(self):
        event = make_event(access_mode=PERSONAL, join_url="")
        self.page()
        OnlineEventChange.objects.create(
            event=event, kind=Kind.ACCESS, student=self.student, changed_at=NOW + timedelta(seconds=1)
        )
        self.assertEqual(self.marks_of(event)[1], ["اطلاعات ورود"])

    def test_the_dashboard_shows_marks_but_never_clears_them(self):
        make_event()
        self.assertContains(self.client.get(DASHBOARD), "online-mark--new")
        self.assertFalse(OnlineEventSeen.objects.exists())

    def test_an_ended_card_is_never_marked(self):
        event = make_event(start_at=NOW - timedelta(hours=2), end_at=NOW - timedelta(hours=1))
        self.assertEqual(self.marks_of(event, Tab.PAST), (False, []))

    def test_one_write_per_page_and_none_when_nothing_is_new(self):
        for index in range(3):
            make_event(title=f"e{index}")

        def writes():
            with CaptureQueriesContext(connection) as captured:
                self.page()
            return [q["sql"] for q in captured if "online_classes_onlineeventseen" in q["sql"] and q["sql"].lstrip().upper().startswith("INSERT")]

        self.assertEqual(len(writes()), 1)
        self.assertEqual(OnlineEventSeen.objects.filter(student=self.student).count(), 3)
        self.assertEqual(writes(), [])


class BadgeTests(StudentClock, TestCase):
    def test_counts_new_and_changed_events_that_have_not_ended(self):
        make_event(title="امروز")
        make_event(title="فردا", start_at=NOW + timedelta(days=1), end_at=NOW + timedelta(days=1, hours=1))
        make_event(title="گذشته", start_at=NOW - timedelta(hours=2), end_at=NOW - timedelta(hours=1))
        self.assertEqual(selectors.unseen_count(self.student), 2)
        self.assertContains(self.client.get(DASHBOARD), 'sidebar-nav__badge" title="رویداد تازه یا تغییرکرده">۲<')
        self.page("today")
        self.assertEqual(selectors.unseen_count(self.student), 1)

    def make_at(self, start, **fields):
        return make_event(start_at=start, end_at=start + timedelta(hours=1), **fields)

    def test_counts_only_the_next_seven_days(self):
        week = NOW + timedelta(days=7)
        self.make_at(week)
        self.assertEqual(selectors.unseen_count(self.student), 1)
        self.make_at(week + timedelta(minutes=1))
        self.assertEqual(selectors.unseen_count(self.student), 1, "starts after the seven days")
        with override_settings(ONLINE_BADGE_DAYS=8):
            self.assertEqual(selectors.unseen_count(self.student), 2)

    def test_live_and_postponed_events_count_whatever_their_date(self):
        self.make_at(NOW - timedelta(minutes=30), title="در حال برگزاری")
        self.assertEqual(selectors.unseen_count(self.student), 1)
        postponed = {"status": OnlineEvent.Status.POSTPONED, "status_note": "بعداً"}
        self.make_at(NOW + timedelta(days=30), **postponed)
        self.make_at(NOW - timedelta(days=2), **postponed)
        self.assertEqual(selectors.unseen_count(self.student), 3)

    def test_a_long_series_counts_only_its_next_week(self):
        sync_series(make_series(self.year))  # 1405/08/16, 18, 23, 25, 30; today is 08/12
        self.assertEqual(selectors.unseen_count(self.student), 2)

    def test_costs_two_queries(self):
        for index in range(5):
            make_event(title=f"e{index}")
        with self.assertNumQueries(2):
            self.assertEqual(selectors.unseen_count(self.student), 5)

    def test_is_lazy_and_free_for_everyone_else(self):
        request = type("Request", (), {"user": self.student.user})()
        context = unseen(request)
        with self.assertNumQueries(0):
            context = unseen(request)  # nothing runs until a template reads it
        self.assertEqual(int(str(context["online_unseen"])), 0)
        anonymous = unseen(type("Request", (), {"user": AnonymousUser()})())
        with self.assertNumQueries(0):
            self.assertEqual(str(anonymous["online_unseen"]), "0")


class UrgentOfferTests(AdminBase, EventPostMixin, TestCase):
    def later(self, hours):
        start = NOW + timedelta(hours=hours)
        return {"start_at": format_jalali_datetime(start), "end_at": format_jalali_datetime(start + timedelta(hours=1))}

    def test_the_checkbox_needs_add_announcement(self):
        event = self.make()
        self.assertContains(self.client.get(change(event.pk)), 'name="urgent_announcement"')
        self.assertNotContains(self.client.get(reverse("admin:online_classes_onlineevent_add")), 'name="urgent_announcement"')
        user = self.branch_admin(self.branch_a)
        user.user_permissions.remove(Permission.objects.get(codename="add_announcement"))
        self.assertNotContains(self.client.get(change(event.pk)), 'name="urgent_announcement"')
        self.post(event, urgent_announcement="on", **self.later(3))
        self.assertFalse(Announcement.objects.exists())

    def test_a_time_change_within_the_window_makes_an_urgent_banner(self):
        event = self.make(join_url="https://example.com/room")
        response = self.post(event, urgent_announcement="on", **self.later(3))
        self.assertEqual(response.status_code, 302)
        banner = Announcement.objects.get()
        event.refresh_from_db()
        self.assertEqual((banner.level, banner.event), (Announcement.Level.URGENT, event))
        self.assertEqual(list(banner.classes.all()), [self.class_a1])
        self.assertFalse(banner.is_whole_school)
        self.assertEqual(to_utc(banner.visible_until), to_utc(event.end_at))
        self.assertIn("زمان این کلاس تغییر کرد", banner.body)
        self.assertNotIn("example.com", banner.title + banner.body)

    def test_outside_the_window_or_without_a_change_nothing_is_made(self):
        event = self.make()
        far = self.post(event, urgent_announcement="on", **self.later(100))
        self.assertFalse(Announcement.objects.exists())
        self.assertIn("۷۲ ساعت", " ".join(m.message for m in far.wsgi_request._messages))
        event.refresh_from_db()
        self.post(event, urgent_announcement="on", title="فقط عنوان")
        self.assertFalse(Announcement.objects.exists())

    @override_settings(ONLINE_URGENT_CHANGE_HOURS=200)
    def test_the_window_comes_from_settings(self):
        event = self.make()
        self.post(event, urgent_announcement="on", **self.later(100))
        self.assertTrue(Announcement.objects.filter(level=Announcement.Level.URGENT).exists())
