"""
Weekly series (Phase 2, §1, D1, D2, D5, D6): concrete occurrences, generated
idempotently; future occurrences follow the series unless detached; started
ones never change.
"""

from datetime import time, timedelta
from io import StringIO
from unittest.mock import patch

import jdatetime
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.moments import as_datetime
from core.testing import make_calendar_event
from online_classes import audience, services
from online_classes.models import OnlineEvent, OnlineSeries
from online_classes.series import reattach, sync_series
from online_classes.testing import NOW, SchoolMixin, make_series

from .test_admin import AdminBase, change

SERIES_ADD = reverse("admin:online_classes_onlineseries_add")


def jdate(day):
    return jdatetime.date(1405, 8, day)


def days_of(series, **filters):
    return sorted(
        event.occurrence_date.day for event in series.occurrences.filter(**filters).order_by("occurrence_date")
    )


class ClockMixin(SchoolMixin):
    def setUp(self):
        self.make_school()
        self.at(NOW)
        self.addCleanup(patch.stopall)

    def at(self, moment):
        if getattr(self, "_clock", None):
            self._clock.stop()
        self._clock = patch("django.utils.timezone.now", return_value=moment)
        self._clock.start()


class GenerationTests(ClockMixin, TestCase):
    def test_creates_the_dates_that_have_not_ended_and_is_idempotent(self):
        series = make_series(self.year)
        report = sync_series(series)
        # Saturdays and Mondays of 1405/08/10..30; Monday 08/11 ended yesterday.
        self.assertEqual(days_of(series), [16, 18, 23, 25, 30])
        self.assertEqual(report.created, 5)

        again = sync_series(series)
        self.assertFalse(again.changed_anything)
        self.assertEqual(series.occurrences.count(), 5)

    def test_occurrences_are_ordinary_events_with_the_series_details_and_times(self):
        series = make_series(self.year, description="بخش اول", join_lead_minutes=5)
        sync_series(series)
        event = series.occurrences.get(occurrence_date=jdate(16))
        self.assertEqual(event.title, series.title)
        self.assertEqual(event.join_url, series.join_url)
        self.assertEqual(event.platform_id, series.platform_id)
        self.assertEqual(event.join_lead_minutes, 5)
        start = timezone.localtime(as_datetime(event.start_at))
        self.assertEqual((start.hour, start.minute), (16, 0))
        self.assertEqual(start.date(), jdate(16).togregorian())
        self.assertTrue(event.is_whole_school)
        self.assertEqual(event.status, OnlineEvent.Status.SCHEDULED)

    def test_a_live_occurrence_today_is_created_but_never_changed(self):
        series = make_series(self.year, weekdays="3", start_time=time(9, 30), end_time=time(11, 0))
        sync_series(series)
        today = series.occurrences.get(occurrence_date=jdate(12))
        series.title = "عنوان تازه"
        series.start_time = time(9, 0)
        series.save()
        sync_series(series)
        today.refresh_from_db()
        self.assertEqual(today.title, "کلاس هفتگی ریاضی")
        future = series.occurrences.get(occurrence_date=jdate(19))
        self.assertEqual(future.title, "عنوان تازه")
        self.assertEqual(timezone.localtime(as_datetime(future.start_at)).hour, 9)

    def test_editing_the_series_updates_future_occurrences_but_not_detached_or_past_ones(self):
        series = make_series(self.year)
        sync_series(series)
        detached = series.occurrences.get(occurrence_date=jdate(18))
        detached.title = "جلسه‌ی ویژه"
        detached.detached = True
        detached.save()

        series.title = "ریاضی پیشرفته"
        series.join_url = "https://example.com/new-room"
        series.save()
        report = sync_series(series)

        self.assertEqual(report.updated, 4)
        titles = dict(series.occurrences.values_list("occurrence_date", "title"))
        self.assertEqual(titles[jdate(18)], "جلسه‌ی ویژه")
        self.assertEqual({titles[jdate(day)] for day in (16, 23, 25, 30)}, {"ریاضی پیشرفته"})

        self.at(NOW + timedelta(days=12))  # 08/24: 16, 18 and 23 are over
        series.title = "بعد از آن"
        series.save()
        sync_series(series)
        titles = dict(series.occurrences.values_list("occurrence_date", "title"))
        self.assertEqual(titles[jdate(16)], "ریاضی پیشرفته")
        self.assertEqual(titles[jdate(25)], "بعد از آن")

    def test_status_and_activity_are_the_occurrences_own(self):
        series = make_series(self.year)
        sync_series(series)
        event = series.occurrences.get(occurrence_date=jdate(16))
        event.status = OnlineEvent.Status.CANCELLED
        event.status_note = "معلم بیمار است"
        event.save()
        series.title = "عنوان دیگر"
        series.save()
        sync_series(series)
        event.refresh_from_db()
        self.assertEqual(event.title, "عنوان دیگر")
        self.assertEqual(event.status, OnlineEvent.Status.CANCELLED)

    def test_dates_that_drop_out_are_deactivated_and_come_back(self):
        series = make_series(self.year)
        sync_series(series)
        detached = series.occurrences.get(occurrence_date=jdate(25))
        detached.detached = True
        detached.save()

        series.weekdays = "0"  # Saturdays only
        series.save()
        report = sync_series(series)
        self.assertEqual(report.deactivated, 1)  # 08/18; 08/25 is detached
        self.assertEqual(days_of(series, is_active=True), [16, 23, 25, 30])
        self.assertEqual([event.pk for event in report.detached_dropped], [detached.pk])

        series.weekdays = "02"
        series.save()
        sync_series(series)
        self.assertEqual(days_of(series, is_active=True), [16, 18, 23, 25, 30])
        self.assertEqual(series.occurrences.count(), 5, "never deleted, never duplicated")

    def test_a_shorter_range_and_an_inactive_series(self):
        series = make_series(self.year)
        sync_series(series)
        series.end_date = jdate(20)
        series.save()
        sync_series(series)
        self.assertEqual(days_of(series, is_active=True), [16, 18])
        series.is_active = False
        series.save()
        sync_series(series)
        self.assertEqual(days_of(series, is_active=True), [])

    def test_the_audience_is_copied_and_follows_the_series(self):
        series = make_series(self.year, {"classes": [self.class_a1], "excluded_students": [self.student_b1]})
        sync_series(series)
        event = series.occurrences.get(occurrence_date=jdate(16))
        self.assertFalse(event.is_whole_school)
        self.assertEqual(list(event.classes.all()), [self.class_a1])
        self.assertEqual(
            set(audience.reached_enrollments(event).values_list("student_id", flat=True)), {self.student_a1.pk}
        )
        series.classes.set([self.class_a2, self.class_b1])
        sync_series(series)
        self.assertEqual(
            set(audience.reached_enrollments(event).values_list("student_id", flat=True)), {self.student_a2.pk}
        )

    def test_reattach_applies_the_series_values_again(self):
        series = make_series(self.year)
        sync_series(series)
        event = series.occurrences.get(occurrence_date=jdate(16))
        event.title = "جدا"
        event.detached = True
        event.save()
        reattach(event)
        event.refresh_from_db()
        self.assertFalse(event.detached)
        self.assertEqual(event.title, series.title)


class SeriesRuleTests(ClockMixin, TestCase):
    def series(self, **fields):
        series = make_series(self.year)
        for name, value in fields.items():
            setattr(series, name, value)
        return series

    def errors(self, **fields):
        with self.assertRaises(ValidationError) as caught:
            self.series(**fields).full_clean()
        return caught.exception.message_dict

    def test_rules(self):
        self.assertIn("weekdays", self.errors(weekdays=""))
        self.assertIn("end_time", self.errors(end_time=time(15, 0)))
        self.assertIn("end_date", self.errors(end_date=jdate(1)))
        self.assertIn("join_url", self.errors(join_url=""))
        self.assertIn("credentials_lead_hours", self.errors(credentials_lead_hours=2))

    def test_the_range_must_be_inside_one_academic_year(self):
        self.assertIn("end_date", self.errors(end_date=jdatetime.date(1406, 8, 1)))
        self.assertIn("start_date", self.errors(start_date=jdatetime.date(1300, 1, 1), end_date=jdatetime.date(1300, 2, 1)))

    def test_thursday_and_friday_are_allowed(self):
        series = self.series(weekdays="56")
        series.full_clean()
        series.save()
        sync_series(series)
        self.assertEqual(days_of(series), [14, 15, 21, 22, 28, 29])


class SeriesAdminTests(AdminBase, TestCase):
    def data(self, **overrides):
        data = {
            "title": "کلاس هفتگی",
            "event_type": "class",
            "platform": self.platform.pk,
            "weekdays": ["0", "2"],
            "start_time": "16:00",
            "end_time": "17:00",
            "start_date": "1405-08-10",
            "end_date": "1405-08-30",
            "access_mode": "shared",
            "join_url": "https://example.com/room",
            "credentials_lead_hours": 0,
            "is_active": "on",
            "classes": [self.class_a1.pk],
        }
        data.update(overrides)
        return {key: value for key, value in data.items() if value is not None}

    def test_adding_a_series_creates_its_occurrences(self):
        response = self.client.post(SERIES_ADD, self.data(), follow=True)
        self.assertEqual(response.status_code, 200)
        series = OnlineSeries.objects.get()
        self.assertEqual(days_of(series), [16, 18, 23, 25, 30])
        self.assertEqual(series.created_by, self.superuser)
        self.assertEqual(series.academic_year, self.year)
        self.assertContains(response, "۵ جلسه ساخته شد")
        page = self.client.get(reverse("admin:online_classes_onlineseries_change", args=[series.pk]))
        self.assertContains(page, f"?series__id__exact={series.pk}")
        self.assertContains(page, "۱ دانش‌آموز مخاطب")

    def test_weekend_days_get_a_note(self):
        response = self.client.post(SERIES_ADD, self.data(weekdays=["5"]), follow=True)
        self.assertContains(response, "پنج‌شنبه یا جمعه")

    def test_a_branch_admin_follows_the_audience_rules(self):
        self.branch_admin(self.branch_a)
        refused = self.client.post(SERIES_ADD, self.data(classes=[self.class_b1.pk]))
        self.assertEqual(refused.status_code, 200)
        self.assertFalse(OnlineSeries.objects.exists())
        self.assertEqual(self.client.post(SERIES_ADD, self.data()).status_code, 302)

    def test_series_are_never_deleted(self):
        self.client.post(SERIES_ADD, self.data())
        series = OnlineSeries.objects.get()
        self.assertEqual(
            self.client.get(reverse("admin:online_classes_onlineseries_delete", args=[series.pk])).status_code, 403
        )

    def occurrence(self):
        self.client.post(SERIES_ADD, self.data())
        return OnlineSeries.objects.get().occurrences.get(occurrence_date=jdate(16))

    def event_post(self, event, **overrides):
        data = self.event_data(
            title=event.title, classes=[self.class_a1.pk], join_url=event.join_url,
            start_at=jdatetime.datetime.fromgregorian(datetime=timezone.localtime(as_datetime(event.start_at))).strftime("%Y/%m/%d %H:%M"),
            end_at=jdatetime.datetime.fromgregorian(datetime=timezone.localtime(as_datetime(event.end_at))).strftime("%Y/%m/%d %H:%M"),
        )
        data.update(overrides)
        return self.client.post(change(event.pk), data)

    def test_editing_an_occurrence_detaches_it(self):
        event = self.occurrence()
        self.assertEqual(self.event_post(event, title="جلسه‌ی جبرانی").status_code, 302)
        event.refresh_from_db()
        self.assertTrue(event.detached)
        self.assertFalse(event.status_by_hand)

    def test_saving_an_occurrence_unchanged_keeps_it_attached(self):
        event = self.occurrence()
        self.assertEqual(self.event_post(event).status_code, 302)
        event.refresh_from_db()
        self.assertFalse(event.detached)

    def test_a_status_set_by_hand_is_recorded(self):
        event = self.occurrence()
        self.event_post(event, status="cancelled", status_note="معلم در دسترس نیست")
        event.refresh_from_db()
        self.assertTrue(event.status_by_hand)
        self.assertFalse(event.detached)

    def test_the_occurrence_page_shows_its_series_and_reattach_is_post_only(self):
        event = self.occurrence()
        OnlineEvent.objects.filter(pk=event.pk).update(detached=True, title="جدا")
        page = self.client.get(change(event.pk))
        self.assertContains(page, "جدا از سری")
        url = reverse("admin:online_classes_onlineevent_reattach", args=[event.pk])
        self.assertContains(page, url)
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertEqual(self.client.post(url).status_code, 302)
        event.refresh_from_db()
        self.assertFalse(event.detached)
        self.assertEqual(event.title, "کلاس هفتگی")

    def test_reattach_needs_change_permission_on_the_occurrence(self):
        event = self.occurrence()
        self.branch_admin(self.branch_b)
        self.assertIn(
            self.client.post(reverse("admin:online_classes_onlineevent_reattach", args=[event.pk])).status_code,
            (403, 404),
        )


class CommandTests(ClockMixin, TestCase):
    def run_command(self, *args):
        out = StringIO()
        call_command("sync_online_series", *args, stdout=out)
        return out.getvalue()

    def test_dry_run_writes_nothing_and_a_second_run_changes_nothing(self):
        series = make_series(self.year)
        output = self.run_command("--dry-run")
        self.assertIn("created=5", output)
        self.assertIn("Dry run", output)
        self.assertFalse(series.occurrences.exists())

        self.assertIn("created=5", self.run_command())
        self.assertIn("created=0 updated=0 deactivated=0 cancelled=0 restored=0", self.run_command())

    def test_one_series_and_an_unknown_id(self):
        first, second = make_series(self.year), make_series(self.year, title="دوم")
        self.run_command("--series", str(first.pk))
        self.assertTrue(first.occurrences.exists())
        self.assertFalse(second.occurrences.exists())
        with self.assertRaisesMessage(Exception, "No series"):
            self.run_command("--series", "9999")


class DuplicateOccurrenceTests(ClockMixin, TestCase):
    """«تکثیر» on an occurrence makes a standalone event, not a second occurrence of the date."""

    def test_the_copy_leaves_the_series(self):
        series = make_series(self.year)
        sync_series(series)
        event = series.occurrences.get(occurrence_date=jdate(16))
        closure = make_calendar_event(self.year, start_date=jdate(16))
        OnlineEvent.objects.filter(pk=event.pk).update(
            detached=True, status_by_hand=True, closure=closure, status="cancelled", status_note="تعطیل"
        )
        event.refresh_from_db()

        copy = services.duplicate_event(event)
        copy.refresh_from_db()
        self.assertIsNone(copy.series)
        self.assertIsNone(copy.occurrence_date)
        self.assertIsNone(copy.closure)
        self.assertFalse(copy.detached)
        self.assertFalse(copy.status_by_hand)
        self.assertEqual((copy.status, copy.status_note, copy.is_active), ("scheduled", "", False))
        self.assertEqual(copy.start_at, event.start_at)
        self.assertEqual(set(copy.classes.all()), set(event.classes.all()))

        event.refresh_from_db()
        self.assertEqual((event.series, event.occurrence_date), (series, jdate(16)), "the original stays")
        self.assertEqual((event.detached, event.status_by_hand, event.closure), (True, True, closure))
        self.assertEqual(series.occurrences.count(), 5)

    def test_a_sync_never_touches_the_copy(self):
        series = make_series(self.year)
        sync_series(series)
        copy = services.duplicate_event(series.occurrences.get(occurrence_date=jdate(16)))
        OnlineSeries.objects.filter(pk=series.pk).update(title="عنوان تازه")
        series.refresh_from_db()
        sync_series(series)
        title = copy.title
        copy.refresh_from_db()
        self.assertEqual(copy.title, title)
