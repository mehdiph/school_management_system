"""
«کلاس‌های آنلاین» of the director (ADR-029): counts by class for the whole
school or one branch, read-only, and never a student's name or a way in.
"""

from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse

from accounts.models import User
from core.testing import make_user
from online_classes.models import AnnouncementAck, OnlineEvent, OnlineEventOpen
from online_classes.testing import NOW, SchoolMixin, make_access, make_announcement, make_event


class OnlinePagesTests(SchoolMixin, TestCase):
    def setUp(self):
        self.make_school()
        clock = patch("django.utils.timezone.now", return_value=NOW)
        clock.start()
        self.addCleanup(clock.stop)
        self.client.force_login(make_user(User.Roles.DIRECTOR))

    def event(self, targets=None, **fields):
        fields.setdefault("start_at", NOW + timedelta(hours=1))
        fields.setdefault("end_at", NOW + timedelta(hours=2))
        return make_event(targets, **fields)

    def titles(self, **params):
        return [item.title for item in self.client.get(reverse("director:online"), params).context["page_obj"]]

    def report(self, about, item, **params):
        return self.client.get(reverse(f"director:online_{about}", args=[item.pk]), params)

    def rows(self, response):
        return {row.class_id: (row.total, row.done) for row in response.context["counts"].classes}

    def test_tabs(self):
        self.event(title="امروز")
        self.event(title="فردا", start_at=NOW + timedelta(days=1), end_at=NOW + timedelta(days=1, hours=1))
        self.event(title="دیروز", start_at=NOW - timedelta(days=1), end_at=NOW - timedelta(hours=23))
        self.event(title="پنهان", is_active=False)
        make_announcement(title="تأییدی", requires_ack=True)
        make_announcement(title="ساده")
        self.assertEqual(self.titles(), ["امروز"])
        self.assertEqual(self.titles(tab="nonsense"), ["امروز"])
        self.assertEqual(self.titles(tab="upcoming"), ["فردا"])
        self.assertEqual(self.titles(tab="past"), ["دیروز"])
        self.assertEqual(self.titles(tab="announcements"), ["تأییدی"])

    def test_the_branch_filter(self):
        self.event({"classes": [self.class_a1]}, title="شعبه‌ی یک")
        self.event({"branches": [self.branch_b]}, title="شعبه‌ی دو")
        self.event(title="همه", start_at=NOW + timedelta(hours=3), end_at=NOW + timedelta(hours=4))
        self.assertEqual(self.titles(branch=self.branch_a.pk), ["شعبه‌ی یک", "همه"])
        self.assertEqual(self.titles(branch=self.branch_b.pk), ["شعبه‌ی دو", "همه"])
        page = self.client.get(reverse("director:online"), {"branch": self.branch_a.pk, "tab": "past"})
        self.assertContains(page, '<input type="hidden" name="tab" value="past">', html=True)

    def test_an_events_counts_by_class(self):
        event = self.event()
        OnlineEventOpen.objects.create(event=event, student=self.student_a1, first_opened_at=NOW, last_opened_at=NOW, count=4)
        response = self.report("event", event)
        self.assertEqual(self.rows(response), {self.class_a1.pk: (1, 1), self.class_a2.pk: (1, 0), self.class_b1.pk: (1, 0)})
        self.assertContains(response, '<td data-label="باز نکرده" class="sv-num">۱</td>', count=2, html=True)
        self.assertContains(response, '<td data-label="باز نکرده" class="sv-num">۰</td>', count=1, html=True)
        self.assertEqual(self.rows(self.report("event", event, branch=self.branch_b.pk)), {self.class_b1.pk: (1, 0)})

    def test_an_announcements_counts(self):
        banner = make_announcement(requires_ack=True)
        AnnouncementAck.objects.create(announcement=banner, student=self.student_b1, acknowledged_at=NOW)
        self.assertEqual(self.rows(self.report("announcement", banner))[self.class_b1.pk], (1, 1))

    def test_no_names_no_way_in_no_export(self):
        for student in (self.student_a1, self.student_b1):
            student.user.first_name, student.user.last_name = "سارا", "پنهان"
            student.user.save()
        shared = self.event(join_url="https://meet.example/private-room")
        personal = self.event(access_mode=OnlineEvent.AccessMode.PERSONAL, join_url="")
        make_access(personal, self.student_a1, username="u-secret", password="p-secret", url="https://meet.example/x-secret")
        OnlineEventOpen.objects.create(event=shared, student=self.student_a1, first_opened_at=NOW, last_opened_at=NOW, count=1)
        pages = [self.client.get(reverse("director:online"))]
        pages += [self.report("event", item, **params) for item in (shared, personal) for params in ({}, {"export": "xlsx"})]
        for page in pages:
            self.assertEqual(page["Content-Type"].split(";")[0], "text/html")
            for text in ("پنهان", "private-room", "secret", self.student_a1.student_code, "xlsx", "/online/manage/"):
                self.assertNotContains(page, text)

    def test_unknown_hidden_and_unacknowledged_items_are_404(self):
        self.assertEqual(self.report("event", self.event(is_active=False)).status_code, 404)
        self.assertEqual(self.report("announcement", make_announcement()).status_code, 404)
        self.assertEqual(self.client.get(reverse("director:online_event", args=[10**9])).status_code, 404)

    def test_read_only_and_only_for_the_director(self):
        event, banner = self.event(), make_announcement(requires_ack=True)
        urls = [reverse("director:online"), reverse("director:online_event", args=[event.pk]),
                reverse("director:online_announcement", args=[banner.pk])]
        for url in urls:
            for method in ("post", "put", "patch", "delete"):
                self.assertEqual(getattr(self.client, method)(url).status_code, 405)
        for role in (User.Roles.TEACHER, User.Roles.SUPERVISOR, User.Roles.STUDENT):
            self.client.force_login(make_user(role))
            for url in urls:
                self.assertEqual(self.client.get(url).status_code, 302)

    def test_without_a_current_year(self):
        event = self.event()
        self.year.is_current = False
        self.year.save()
        self.assertContains(self.client.get(reverse("director:online")), "سال تحصیلی جاری تعریف نشده است")
        self.assertContains(self.report("event", event), "سال تحصیلی جاری تعریف نشده است")

    def test_query_counts_do_not_grow(self):
        event = self.event()
        self.client.get(reverse("director:online"))

        def count():
            with self.assertNumQueries(12):
                self.client.get(reverse("director:online"))
            with self.assertNumQueries(12):
                self.report("event", event)

        count()
        for _ in range(10):
            self.event()
        count()
