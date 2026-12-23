"""
«کلاس‌های آنلاین» of the director (ADR-029): counts by class for the whole
school or one branch, read-only, and never a student's name or a way in.
"""

import re
from datetime import timedelta
from html import unescape
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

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

    def test_the_type_and_grade_filters(self):
        later = {"start_at": NOW + timedelta(hours=3), "end_at": NOW + timedelta(hours=4)}
        self.event({"classes": [self.class_a1]}, title="کلاس a1")
        self.event({"classes": [self.class_a2]}, title="کلاس a2")
        self.event({"classes": [self.class_b1]}, title="آزمون b1", event_type="exam")
        self.event({"grades": [self.grade_1]}, title="آزمون پایه", event_type="exam", **later)
        make_announcement({"grades": [self.grade_1]}, title="بنر ۱", requires_ack=True)
        make_announcement({"classes": [self.class_a2]}, title="بنر ۲", requires_ack=True)
        a, b, one, two = self.branch_a.pk, self.branch_b.pk, self.grade_1.pk, self.grade_2.pk
        for params, expected in (
            ({"type": "exam"}, ["آزمون b1", "آزمون پایه"]),
            ({"type": "class"}, ["کلاس a1", "کلاس a2"]),
            ({"type": "meeting"}, []),
            ({"grade": two}, ["کلاس a2"]),
            ({"grade": one, "branch": a}, ["کلاس a1", "آزمون پایه"]),
            ({"grade": one, "branch": a, "type": "exam"}, ["آزمون پایه"]),
            ({"grade": two, "branch": b}, []),
            ({"grade": one, "tab": "upcoming"}, []),
            ({"grade": two, "tab": "announcements"}, ["بنر ۲"]),
            ({"grade": one, "tab": "announcements", "type": "exam"}, ["بنر ۱"]),
        ):
            with self.subTest(params):
                self.assertEqual(self.titles(**params), expected)

    def test_unknown_values_are_ignored(self):
        self.event(title="همه")
        for params in ({"type": "nonsense"}, {"grade": 10**9}, {"grade": "x"}, {"grade": "", "type": ""}):
            page = self.client.get(reverse("director:online"), params)
            self.assertEqual([item.title for item in page.context["page_obj"]], ["همه"])
            self.assertNotContains(page, "معتبر نیست")
        self.assertNotIn("nonsense", self.client.get(reverse("director:online"), {"type": "nonsense"}).context["list_query"])

    def test_the_filters_stay_through_tabs_pages_and_a_report(self):
        for n in range(45):
            self.event({"grades": [self.grade_1]}, title=f"آزمون {n}", event_type="exam")
        self.event({"classes": [self.class_a2]}, title="نامربوط")
        chosen = {"branch": self.branch_a.pk, "grade": self.grade_1.pk, "type": "exam"}
        page = self.client.get(reverse("director:online"), {**chosen, "tab": "today", "page": 2})
        self.assertEqual((page.context["page_obj"].number, page.context["page_obj"].paginator.count), (2, 45))

        def links(response, text):
            found = [unescape(url) for url in re.findall(r'href="([^"]*)"', response.content.decode())]
            return [parse_qs(urlsplit(url).query) for url in found if text in url]

        kept = {name: [str(value)] for name, value in chosen.items()}
        self.assertEqual(links(page, "tab=past")[0], {**kept, "tab": ["past"]}, "another tab opens on its first page")
        self.assertEqual(links(page, "page=3")[0], {**kept, "tab": ["today"], "page": ["3"]})
        self.assertContains(page, f'<option value="{self.grade_1.pk}" selected>')
        self.assertContains(page, '<option value="exam" selected>')

        event = page.context["page_obj"][0]
        place = {**kept, "tab": ["today"], "page": ["2"]}
        self.assertIn(place, links(page, f"/online/event/{event.pk}/"))
        report = self.report("event", event, **{name: value[0] for name, value in place.items()})
        self.assertIn(place, links(report, "/director/online/?"))
        self.assertContains(report, '<input type="hidden" name="type" value="exam">', html=True)
        self.assertIn({"branch": kept["branch"]}, links(report, "/director/attendance/"), "the menu keeps the branch only")

    def test_the_grade_narrows_an_items_numbers(self):
        event, banner = self.event(), make_announcement(requires_ack=True)
        for about, item in (("event", event), ("announcement", banner)):
            self.assertEqual(set(self.rows(self.report(about, item, grade=self.grade_1.pk))), {self.class_a1.pk, self.class_b1.pk})
            self.assertEqual(set(self.rows(self.report(about, item, grade=self.grade_1.pk, branch=self.branch_b.pk))), {self.class_b1.pk})
            self.assertEqual(set(self.rows(self.report(about, item, type="exam"))), {self.class_a1.pk, self.class_a2.pk, self.class_b1.pk})
        self.assertContains(self.report("event", event, grade=self.grade_2.pk, branch=self.branch_b.pk), "با این فیلترها نمی‌رسد")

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
        pages += [self.report("event", item, **params) for item in (shared, personal) for params in ({}, {"export": "xlsx"}, {"grade": self.grade_1.pk, "type": "class"})]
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

        chosen = {"branch": self.branch_a.pk, "grade": self.grade_1.pk, "type": "class"}

        def count():
            for params, queries in (({}, 13), (chosen, 14)):  # the grades, and the chosen classes
                with self.assertNumQueries(queries):
                    self.client.get(reverse("director:online"), params)
                with self.assertNumQueries(queries):
                    self.report("event", event, **params)

        count()
        for _ in range(10):
            self.event()
        count()
