"""
Recordings and «کارنامه» for students (Phase 3, §1): the «گذشته» tab, the
archive page, and the links' own URLs. The outside address is in no page.
"""

from datetime import timedelta

import jdatetime
from django.conf import settings
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from core.moments import to_utc
from core.testing import make_academic_year, make_enrollment, make_school_class, make_subject, make_user
from online_classes.models import OnlineEvent, OnlineEventOpen, OnlineEventSeen
from online_classes.testing import NOW, make_access, make_event, make_group, make_link
from student.models.student_enrollment import StudentEnrollment

from .test_series import jdate
from .test_student_pages import ClockMixin

ARCHIVE = reverse("online_classes:archive")
ONLINE = reverse("online_classes:online")
PERSONAL = OnlineEvent.AccessMode.PERSONAL
Status = OnlineEvent.Status
EXPIRED = "مهلت دیدن این ضبط تمام شده است"


def link_url(link):
    return reverse("online_classes:link", args=[link.pk])


def ago(**delta):
    """A one-hour event that ended ``delta`` before ``NOW``."""

    end = NOW - timedelta(**delta)
    return {"start_at": end - timedelta(hours=1), "end_at": end}


class LinkUrlTests(ClockMixin, TestCase):
    def status(self, link):
        return self.client.get(link_url(link)).status_code

    def test_redirects_with_the_join_views_headers_and_records_nothing(self):
        link = make_link(make_event(**ago(hours=1)), url="https://files.example/private-file")
        response = self.client.get(link_url(link))
        self.assertEqual((response.status_code, response["Location"]), (302, "https://files.example/private-file"))
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(response["Referrer-Policy"], "no-referrer")
        self.assertFalse(OnlineEventOpen.objects.exists())
        for page in (self.page("past"), self.client.get(ARCHIVE)):
            self.assertContains(page, link_url(link))
            self.assertNotContains(page, "private-file")

    def test_only_the_events_audience(self):
        for targets, status in (
            ({"classes": [self.class_a1]}, 302), ({"classes": [self.class_a2]}, 404),
            ({"students": [self.student]}, 302),
            ({"classes": [self.class_a1], "excluded_students": [self.student]}, 404), ({}, 404),
            ({"groups": [make_group(self.branch_a, self.year, [self.student])]}, 302),
        ):
            with self.subTest(targets=list(targets)):
                link = make_link(make_event(targets, **ago(hours=1)))
                self.assertEqual(self.status(link), status)
                for page in (self.page("past"), self.client.get(ARCHIVE)):
                    self.assertEqual(link_url(link) in page.content.decode(), status == 302)

    def test_only_while_the_event_counts_as_held(self):
        link = make_link(make_event(**ago(hours=1)))
        for change in (
            {"status": Status.CANCELLED}, {"status": Status.POSTPONED}, {"is_active": False},
            {"end_at": NOW + timedelta(days=1)},
        ):
            with self.subTest(change):
                before = {name: getattr(link.event, name) for name in change}
                OnlineEvent.objects.filter(pk=link.event_id).update(**change)
                self.assertEqual(self.status(link), 404)
                self.assertNotContains(self.client.get(ARCHIVE), link_url(link))
                OnlineEvent.objects.filter(pk=link.event_id).update(**{name: to_utc(value) if name == "end_at" else value for name, value in before.items()})
        self.assertEqual(self.status(link), 302)

    def test_an_expired_recording_is_hidden_and_its_url_refuses(self):
        event = make_event(**ago(hours=1))
        link, results = make_link(event, available_until=jdate(12)), make_link(event, kind="results")
        self.at(NOW.replace(hour=23, minute=59))
        self.assertEqual(self.status(link), 302, "its last day, to the end")
        self.at(NOW + timedelta(hours=14))
        response = self.client.get(link_url(link), follow=True)
        self.assertRedirects(response, ARCHIVE)
        self.assertContains(response, EXPIRED)
        self.assertNotContains(response, link_url(link))
        self.assertContains(response, link_url(results))
        self.assertNotContains(self.page("past"), link_url(link))
        OnlineEvent.objects.filter(pk=event.pk).update(is_whole_school=False)
        self.assertEqual(self.status(link), 404, "an expired link of someone else's event isn't told apart")

    def test_a_bad_address_written_past_the_form_never_opens(self):
        link = make_link(make_event(**ago(hours=1)), url="javascript:alert(1)")
        self.assertEqual(self.client.get(link_url(link))["Location"], ARCHIVE)

    def test_students_only(self):
        link = make_link(make_event(**ago(hours=1)))
        for user in (make_user(User.Roles.TEACHER), make_user(User.Roles.DIRECTOR), None):
            self.client.logout()
            if user:
                self.client.force_login(user)
            for url in (link_url(link), ARCHIVE):
                self.assertNotIn("files.example", self.client.get(url).get("Location", ""))
                self.assertNotEqual(self.client.get(url).status_code, 200)

    def test_an_unknown_id(self):
        self.assertEqual(self.client.get(reverse("online_classes:link", args=[10**9])).status_code, 404)


class YearTests(ClockMixin, TestCase):
    """The archive's range (D5) and a student who changed class (D4)."""

    def setUp(self):
        super().setUp()
        self.year_start = self.year.start_date.togregorian()

    def test_last_years_event_for_the_grade_stays_closed(self):
        days = (NOW.date() - self.year_start).days
        last_year = make_link(make_event({"grades": [self.grade_1]}, **ago(days=days + 5)))
        this_year = make_link(make_event({"grades": [self.grade_1]}, **ago(days=days - 1)))
        self.assertEqual(self.client.get(link_url(last_year)).status_code, 404)
        self.assertEqual(self.client.get(link_url(this_year)).status_code, 302)
        page = self.client.get(ARCHIVE)
        self.assertNotContains(page, link_url(last_year))
        self.assertContains(page, link_url(this_year))

    def test_early_in_the_year_the_range_is_the_past_tabs(self):
        self.at(NOW - timedelta(days=(NOW.date() - self.year_start).days - 2))  # two days in
        now = timezone.now()
        inside = make_link(make_event(start_at=now - timedelta(days=settings.ONLINE_PAST_DAYS - 1)))
        outside = make_link(make_event(start_at=now - timedelta(days=settings.ONLINE_PAST_DAYS + 1)))
        self.assertContains(self.page("past"), link_url(inside))
        self.assertEqual(self.client.get(link_url(inside)).status_code, 302)
        self.assertEqual(self.client.get(link_url(outside)).status_code, 404)

    def test_a_student_who_changed_class_sees_the_new_classs_archive(self):
        old = make_link(make_event({"classes": [self.class_a1]}, **ago(days=20)))
        new = make_link(make_event({"classes": [self.class_a2]}, **ago(days=20)))
        by_name = make_link(make_event({"students": [self.student]}, **ago(days=20)))
        self.enrollment.school_class = self.class_a2
        self.enrollment.save()
        page = self.client.get(ARCHIVE)
        self.assertEqual([self.client.get(link_url(link)).status_code for link in (old, new, by_name)], [404, 302, 302])
        self.assertNotContains(page, link_url(old))
        self.assertContains(page, link_url(new))

    def test_a_new_current_year_closes_the_old_archive(self):
        link = make_link(make_event(**ago(days=20)))
        self.year.is_current = False
        self.year.save()
        self.assertEqual(self.client.get(link_url(link)).status_code, 404)
        self.assertContains(self.client.get(ARCHIVE), "ثبت‌نام فعالی برای این سال پیدا نشد")
        following = make_academic_year(start_date=jdatetime.date(1405, 8, 5), is_current=True)
        make_enrollment(self.student, make_school_class(self.branch_a, self.grade_1, following))
        self.assertEqual(self.client.get(link_url(link)).status_code, 404)


class ArchivePageTests(ClockMixin, TestCase):
    def titles(self, **params):
        response = self.client.get(ARCHIVE, params)
        self.assertEqual(response.status_code, 200)
        return [card.event.title for card in response.context["cards"]]

    def test_what_is_listed_newest_first(self):
        make_event(title="قدیمی", **ago(days=30))
        make_event(title="لغو", status=Status.CANCELLED, status_note="بیماری", **ago(days=20))
        make_event(title="دیروز", **ago(days=1))
        make_event(title="معلق", status=Status.POSTPONED, **ago(days=2))
        make_event(title="پنهان", is_active=False, **ago(days=2))
        make_event(title="آینده")
        self.assertEqual(self.titles(), ["دیروز", "لغو", "قدیمی"])

    def test_filters(self):
        maths, art, unseen = make_subject(), make_subject(), make_subject()
        make_event({"classes": [self.class_a2]}, subject=unseen, **ago(days=3))
        make_link(make_event(title="ریاضی مهر", subject=maths, **ago(days=20)))
        make_event(title="ریاضی آبان", subject=maths, **ago(days=2))
        make_link(make_event(title="هنر", subject=art, **ago(days=1)), available_until=jdate(5))
        page = self.client.get(ARCHIVE)
        self.assertEqual(set(page.context["subjects"]), {maths, art})
        self.assertEqual([value for value, _ in page.context["months"]], ["1405-08", "1405-07"])
        self.assertEqual(self.titles(subject=maths.pk), ["ریاضی آبان", "ریاضی مهر"])
        self.assertEqual(self.titles(month="1405-07"), ["ریاضی مهر"])
        self.assertEqual(self.titles(month="1405-08"), ["هنر", "ریاضی آبان"])
        self.assertEqual(self.titles(linked="1"), ["ریاضی مهر"], "an expired link doesn't count")
        self.assertEqual(self.titles(subject=maths.pk, month="1405-08", linked="1"), [])

    def test_unknown_filter_values_are_ignored(self):
        make_event(title="یک", **ago(days=1))
        for params in ({"subject": "x"}, {"subject": 10**30}, {"month": "9999-12"}, {"month": "1405-13"}, {"linked": "2"}, {"page": "x"}):
            with self.subTest(params):
                self.assertEqual(self.titles(**params), ["یک"])

    def test_the_months_edges_are_tehran_midnights(self):
        first = timezone.make_aware(timezone.datetime(2026, 10, 23, 0, 0))  # 1 Aban 1405
        make_event(title="اول آبان", start_at=first)
        make_event(title="آخر مهر", start_at=first - timedelta(minutes=1))
        self.assertEqual(self.titles(month="1405-08"), ["اول آبان"])
        self.assertEqual(self.titles(month="1405-07"), ["آخر مهر"])

    def test_pages_keep_the_filters(self):
        for number in range(21):
            make_link(make_event(title=f"e{number}", **ago(days=1, minutes=number)))
        page = self.client.get(ARCHIVE, {"linked": "1"})
        self.assertEqual(len(page.context["cards"]), 20)
        self.assertContains(page, "?linked=1&amp;page=2")
        self.assertEqual(self.titles(linked="1", page=2), ["e20"])

    def test_a_personal_event_reads_no_access_row_and_shows_no_warning(self):
        event = make_event(access_mode=PERSONAL, **ago(days=1))
        make_access(event, self.student, username="u-secret", password="p-secret", url="https://x.example/s-secret")
        with CaptureQueriesContext(connection) as captured:
            page = self.client.get(ARCHIVE)
        self.assertNotIn("onlineeventaccess", " ".join(query["sql"] for query in captured))
        self.assertNotContains(page, "secret")
        self.assertNotContains(page, "لینک شما هنوز ثبت نشده")

    def test_looking_at_the_archive_marks_nothing_as_seen(self):
        make_event(**ago(days=1))
        self.assertNotContains(self.client.get(ARCHIVE), "online-mark")
        self.assertFalse(OnlineEventSeen.objects.exists())

    def test_the_tabs_lead_here_and_back(self):
        self.assertContains(self.page(), f'href="{ARCHIVE}"')
        self.assertContains(self.client.get(ARCHIVE), f'href="{ONLINE}?tab=past"')

    def test_query_counts_do_not_grow(self):
        def seed(count):
            for number in range(count):
                event = make_event({"classes": [self.class_a1]}, subject=make_subject(), access_mode=PERSONAL, **ago(days=1, minutes=number))
                make_access(event, self.student, username="u")
                make_link(event)
                make_link(event, kind="results")

        def count(url, **params):
            with CaptureQueriesContext(connection) as captured:
                self.assertEqual(self.client.get(url, params).status_code, 200)
            return len(captured)

        seed(1)
        self.client.get(ARCHIVE)  # the first request also fills the site-wide caches
        small = count(ARCHIVE), count(ONLINE, tab="past")
        seed(15)
        self.assertEqual((count(ARCHIVE), count(ONLINE, tab="past")), small)
        self.assertEqual(small, self.LOCKED)

    #: The archive: subjects, count, events and links after the enrolment. The «گذشته» tab: the student page's 15 and the links.
    LOCKED = (17, 16)
