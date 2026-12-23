"""
The panels' pages (Phase 2, Part B): who can open what, forged ids in the URL
and in the form, and what a save writes. ``AccessMatrixTests`` walks the whole
URLconf, so a new page can't be left out of it.
"""

from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import Permission
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from accounts.models import User
from core.moments import format_jalali_datetime
from core.testing import make_school_class, make_superuser, make_user
from online_classes import manage_urls
from online_classes.models import Announcement, OnlineEvent
from online_classes.testing import NOW, PanelMixin, make_access, make_announcement, make_event, make_link, make_platform
from student.selectors import current_enrollment

from .. import audience, changes

PERSONAL = OnlineEvent.AccessMode.PERSONAL


def url(name, *args):
    return reverse(f"online_manage:{name}", args=args)


class PanelPageBase(PanelMixin):
    def setUp(self):
        self.make_panels()
        self.platform = make_platform()
        clock = patch("django.utils.timezone.now", return_value=NOW)
        clock.start()
        self.addCleanup(clock.stop)

    def login(self, user):
        self.client.force_login(user)
        return user

    def own_event(self, user=None, targets=None, **fields):
        fields.setdefault("platform", self.platform)
        return make_event(targets or {"classes": [self.class_a1]}, created_by=user or self.teacher, **fields)

    def event_data(self, **overrides):
        start = NOW + timedelta(hours=1)
        data = {
            "title": "کلاس", "event_type": "class", "platform": self.platform.pk,
            "start_at": format_jalali_datetime(start), "end_at": format_jalali_datetime(start + timedelta(hours=1)),
            "status": "scheduled", "access_mode": "shared", "join_url": "https://example.com/room",
            "credentials_lead_hours": 0, "is_active": "on", "classes": [self.class_a1.pk],
        }
        data.update(overrides)
        return {key: value for key, value in data.items() if value is not None}

    def sees(self, student, item):
        return audience.visible_to(type(item).objects.filter(pk=item.pk), current_enrollment(student)).exists()


class AccessMatrixTests(PanelPageBase, TestCase):
    """Nobody but the author opens a page about an item; nobody but a teacher or supporter opens any page."""

    #: Pages without an item: open to both roles (``add`` needs a class).
    SHARED = {"events", "event_add", "reports"}
    #: Read-only reports, open to whoever has a class the item reaches (D28; ``test_manage_reports``).
    REPORTS = {"report_event", "report_announcement"}
    #: The supporter's announcements (``AnnouncementPageTests``).
    ANNOUNCEMENTS = {
        "announcements", "announcement_add", "announcement", "announcement_students", "announcement_exclude",
    }

    def targets(self):
        """``{url name: url args}`` for every page about the teacher's own item."""

        self.event = self.own_event(access_mode=PERSONAL, join_url="", start_at=NOW - timedelta(hours=2))  # held: takes links
        row = make_access(self.event, self.student_a1, password="p-secret")
        link = make_link(self.event, created_by=self.teacher)
        names = ("event", "event_links", "event_students", "event_exclude", "event_access_add", "event_access_template", "event_access_import")
        return {**{name: (self.event.pk,) for name in names}, "event_access": (self.event.pk, row.pk),
                "event_link": (self.event.pk, link.pk), "event_link_delete": (self.event.pk, link.pk)}

    def test_every_page_is_covered(self):
        names = {pattern.name for pattern in manage_urls.urlpatterns}
        self.assertEqual(names, self.SHARED | self.REPORTS | self.ANNOUNCEMENTS | set(self.targets()))

    def test_only_the_author_reaches_an_items_pages(self):
        second_maths, _ = self.make_teacher(self.branch_a)
        strangers = [self.colleague, second_maths, self.supporter, self.other_supporter]
        targets = self.targets()
        for user in strangers:
            self.login(user)
            for name, args in targets.items():
                for method in ("get", "post"):
                    with self.subTest(user=user, page=name, method=method):
                        response = getattr(self.client, method)(url(name, *args), {"title": "عوض شد"})
                        self.assertIn(response.status_code, (404, 405))
        self.event.refresh_from_db()
        self.assertEqual(self.event.title, "کلاس ریاضی")

    def test_other_roles_reach_nothing(self):
        targets = {**{name: () for name in self.SHARED}, **self.targets(), **{name: (1,) for name in self.REPORTS},
                   **{name: () if name in ("announcements", "announcement_add") else (1,) for name in self.ANNOUNCEMENTS}}
        others = [self.student_a1.user, make_user(User.Roles.DIRECTOR), make_superuser(), None]
        for user in others:
            self.client.logout()
            if user is not None:
                self.login(user)
            for name, args in targets.items():
                for method in ("get", "post"):
                    with self.subTest(user=user, page=name, method=method):
                        response = getattr(self.client, method)(url(name, *args))
                        self.assertEqual(response.status_code, 302)
                        self.assertNotIn("/online/manage/", response["Location"].split("?")[0])

    def test_absurd_ids_are_404(self):
        self.login(self.teacher)
        for name, args in self.targets().items():
            with self.subTest(name):
                self.assertIn(self.client.get(url(name, *[10**30 for _ in args])).status_code, (404, 405))
        for name in self.REPORTS:
            self.assertEqual(self.client.get(url(name, 10**30)).status_code, 404)
        for field in ("class_subject", "platform"):
            response = self.client.post(url("event_add"), self.event_data(**{field: 10**30}))
            self.assertIn(field, response.context["form"].errors)

    def test_the_author_opens_them(self):
        targets = {**{name: () for name in self.SHARED}, **self.targets()}
        self.login(self.teacher)
        for name, args in targets.items():
            with self.subTest(name):
                response = self.client.get(url(name, *args))
                self.assertIn(response.status_code, (200, 405))
                self.assertIn("no-store", response["Cache-Control"])

    def test_admin_permissions_open_nothing_more(self):
        """A teacher who is also a superuser with every permission is held to the same scope (D20)."""

        self.colleague.is_superuser = self.colleague.is_staff = True
        self.colleague.save()
        self.colleague.user_permissions.set(Permission.objects.filter(content_type__app_label="online_classes"))
        self.login(self.colleague)
        for name, args in self.targets().items():
            with self.subTest(name):
                self.assertIn(self.client.get(url(name, *args)).status_code, (404, 405))
        response = self.client.post(url("event_add"), self.event_data(classes=[self.class_b1.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(OnlineEvent.objects.filter(created_by=self.colleague).exists())


class EventPageTests(PanelPageBase, TestCase):
    def add(self, user, **overrides):
        self.login(user)
        return self.client.post(url("event_add"), self.event_data(**overrides))

    def test_a_teacher_adds_an_event_their_class_sees(self):
        response = self.add(self.teacher, class_subject=self.maths_a1.pk)
        event = OnlineEvent.objects.get()
        self.assertRedirects(response, url("event", event.pk))
        self.assertEqual((event.created_by, event.updated_by), (self.teacher, self.teacher))
        self.assertEqual(event.subject, self.maths)
        self.assertTrue(self.sees(self.student_a1, event))
        self.assertFalse(self.sees(self.student_a2, event))
        self.assertFalse(event.is_whole_school)

    def test_a_supporter_adds_an_event_without_a_lesson_field(self):
        self.login(self.supporter)
        self.assertNotContains(self.client.get(url("event_add")), "class_subject")
        self.add(self.supporter, class_subject=self.maths_a1.pk)
        self.assertIsNone(OnlineEvent.objects.get().class_subject)

    def test_only_their_classes_are_offered(self):
        self.login(self.teacher)
        page = self.client.get(url("event_add"))
        self.assertEqual({c.pk for c in page.context["form"].fields["classes"].queryset}, {self.class_a1.pk, self.class_a2.pk})
        self.assertEqual(
            {c.pk for c in page.context["form"].fields["class_subject"].queryset}, {self.maths_a1.pk, self.science_a2.pk}
        )

    def test_forged_class_ids_are_refused(self):
        same_branch = make_school_class(self.branch_a, self.grade_1, self.year)
        inactive = make_school_class(self.branch_a, self.grade_1, self.year, is_active=False)
        for user, classes in (
            (self.teacher, (self.class_b1, same_branch, inactive)),
            (self.supporter, (self.class_a2, self.class_b1, same_branch)),
        ):
            for school_class in classes:
                with self.subTest(user=user, school_class=school_class):
                    response = self.add(user, classes=[self.class_a1.pk, school_class.pk])
                    self.assertEqual(response.status_code, 200)
                    self.assertIn("classes", response.context["form"].errors)
        self.assertFalse(OnlineEvent.objects.exists())

    def test_a_class_is_required(self):
        self.assertIn("classes", self.add(self.teacher, classes=[]).context["form"].errors)

    def test_forged_fields_are_ignored(self):
        """Fields the form doesn't have: no wider audience, no other owner, no series, no urgent banner."""

        self.add(
            self.teacher, is_whole_school="on", branches=[self.branch_b.pk], grades=[self.grade_2.pk],
            students=[self.student_b1.pk], excluded_students=[self.student_a1.pk], created_by=self.colleague.pk,
            series=1, detached="on", urgent_announcement="on", subject=self.art.pk,
        )
        event = OnlineEvent.objects.get()
        self.assertEqual(event.created_by, self.teacher)
        self.assertIsNone(event.series)
        self.assertIsNone(event.subject)
        self.assertFalse(event.is_whole_school)
        for name in ("branches", "grades", "students", "groups", "excluded_students"):
            self.assertFalse(getattr(event, name).exists(), name)
        self.assertEqual(event.announcements.count(), 0)

    def test_someone_elses_lesson_and_an_inactive_platform_are_refused(self):
        errors = self.add(self.teacher, class_subject=self.art_a1.pk).context["form"].errors
        self.assertIn("class_subject", errors)
        off = make_platform(is_active=False)
        self.assertIn("platform", self.add(self.teacher, platform=off.pk).context["form"].errors)

    def test_the_lessons_class_must_be_chosen(self):
        errors = self.add(self.teacher, class_subject=self.science_a2.pk).context["form"].errors
        self.assertIn("class_subject", errors)

    def test_editing_records_the_change_and_keeps_exclusions(self):
        event = self.own_event(class_subject=self.maths_a1)
        event.excluded_students.add(self.student_a1)
        self.login(self.teacher)
        start = NOW + timedelta(hours=5)
        response = self.client.post(url("event", event.pk), self.event_data(
            title="تازه", start_at=format_jalali_datetime(start), end_at=format_jalali_datetime(start + timedelta(hours=1)),
            classes=[self.class_a1.pk, self.class_a2.pk], class_subject=self.science_a2.pk,
        ))
        self.assertEqual(response.status_code, 302)
        event = OnlineEvent.objects.get()
        self.assertEqual((event.title, event.subject, event.start), ("تازه", self.science, start))
        self.assertEqual(event.excluded_students.get(), self.student_a1)
        change = event.changes.get()
        self.assertEqual((change.kind, change.changed_by), (changes.Kind.TIME, self.teacher))

    def test_cancelling_needs_a_note(self):
        event = self.own_event()
        self.login(self.teacher)
        response = self.client.post(url("event", event.pk), self.event_data(status="cancelled"))
        self.assertIn("status_note", response.context["form"].errors)
        self.client.post(url("event", event.pk), self.event_data(status="cancelled", status_note="بیماری"))
        event.refresh_from_db()
        self.assertTrue(event.is_cancelled)

    def test_an_item_that_left_the_classes_is_a_title_only(self):
        event = self.own_event(title="آزمون سری")
        self.login(self.teacher)
        self.assertContains(self.client.get(url("events")), url("event", event.pk))
        event.classes.add(self.class_b1)  # an admin widened it
        page = self.client.get(url("events"))
        self.assertContains(page, "آزمون سری")
        self.assertContains(page, "خارج از کلاس‌های فعلی شما")
        self.assertNotContains(page, url("event", event.pk))
        self.assertEqual(self.client.get(url("event", event.pk)).status_code, 404)

    def test_the_list_has_only_their_own(self):
        self.own_event(title="مال من")
        self.own_event(self.colleague, title="مال همکار")
        make_event(title="مال مدرسه")
        self.login(self.teacher)
        page = self.client.get(url("events"))
        self.assertContains(page, "مال من")
        self.assertNotContains(page, "مال همکار")
        self.assertNotContains(page, "مال مدرسه")

    def test_nothing_leaks_out_of_the_page_body(self):
        """The shells' ``<head>`` has blocks of its own; a page's block must not land there."""

        self.own_event()
        for user in (self.teacher, self.supporter):
            self.login(user)
            head = self.client.get(url("events")).content.decode().split("</head>")[0]
            self.assertNotIn(" تا ", head)

    def test_without_a_class_there_is_nothing_to_add(self):
        newcomer, assignment = self.make_teacher(self.branch_a)
        self.login(newcomer)
        page = self.client.get(url("events"))
        self.assertContains(page, "کلاسی برای شما ثبت نشده است")
        self.assertNotContains(page, url("event_add"))
        self.assertEqual(self.client.get(url("event_add")).status_code, 404)

    def test_the_list_does_not_grow_with_items(self):
        self.login(self.teacher)
        self.own_event()
        self.client.get(url("events"))

        def count():
            with self.assertNumQueries(self.LIST_QUERIES):
                self.client.get(url("events"))

        count()
        for _ in range(15):
            self.own_event(targets={"classes": [self.class_a1, self.class_a2]})
        count()

    LIST_QUERIES = 19

    def test_both_sidebars_link_here(self):
        for user, page in ((self.teacher, reverse("core:dashboard")), (self.supporter, url("events"))):
            self.login(user)
            self.assertContains(self.client.get(page), f'href="{url("events")}"')


    def test_a_lesson_set_by_an_admin_is_kept(self):
        event = self.own_event(class_subject=self.art_a1)
        self.login(self.teacher)
        self.client.post(url("event", event.pk), self.event_data(class_subject=self.art_a1.pk, title="تازه"))
        event.refresh_from_db()
        self.assertEqual((event.title, event.class_subject), ("تازه", self.art_a1))


class AnnouncementPageTests(PanelPageBase, TestCase):
    """A supporter's announcements (D25); a teacher has none."""

    def data(self, **overrides):
        data = {
            "title": "جلسه", "body": "متن", "level": "important", "classes": [self.class_a1.pk],
            "visible_from": format_jalali_datetime(NOW - timedelta(hours=1)),
            "visible_until": format_jalali_datetime(NOW + timedelta(days=1)),
            "requires_ack": "on", "is_dismissible": "on", "is_active": "on",
        }
        return {**data, **overrides}

    def own(self, user=None, **fields):
        return make_announcement({"classes": [self.class_a1]}, created_by=user or self.supporter, **fields)

    def test_adding_one_their_class_sees(self):
        self.login(self.supporter)
        response = self.client.post(url("announcement_add"), self.data())
        banner = Announcement.objects.get()
        self.assertRedirects(response, url("announcement", banner.pk))
        self.assertEqual((banner.created_by, banner.level, banner.requires_ack), (self.supporter, "important", True))
        self.assertTrue(self.sees(self.student_a1, banner))
        self.assertFalse(self.sees(self.student_a2, banner))

    def test_urgent_is_refused_and_other_fields_ignored(self):
        self.login(self.supporter)
        page = self.client.post(url("announcement_add"), self.data(level="urgent"))
        self.assertIn("level", page.context["form"].errors)
        self.client.post(url("announcement_add"), self.data(
            is_pinned="on", priority="99", is_whole_school="on", created_by=self.other_supporter.pk,
            branches=[self.branch_b.pk], students=[self.student_b1.pk],
        ))
        banner = Announcement.objects.get()
        self.assertEqual((banner.is_pinned, banner.priority, banner.is_whole_school), (False, 0, False))
        self.assertEqual(banner.created_by, self.supporter)
        self.assertFalse(banner.branches.exists() or banner.students.exists())

    def test_forged_classes_and_events_are_refused(self):
        self.login(self.supporter)
        for school_class in (self.class_a2, self.class_b1):
            page = self.client.post(url("announcement_add"), self.data(classes=[school_class.pk]))
            self.assertIn("classes", page.context["form"].errors)
        for event in (make_event(), self.own_event(self.colleague)):
            page = self.client.post(url("announcement_add"), self.data(event=event.pk))
            self.assertIn("event", page.context["form"].errors)
        self.assertFalse(Announcement.objects.exists())
        mine = self.own_event(self.supporter)
        self.client.post(url("announcement_add"), self.data(event=mine.pk))
        self.assertEqual(Announcement.objects.get().event, mine)

    def test_saving_keeps_what_an_admin_set(self):
        event = make_event()
        banner = self.own(priority=5, is_pinned=True, event=event)
        self.login(self.supporter)
        self.client.post(url("announcement", banner.pk), self.data(event=event.pk))
        banner.refresh_from_db()
        self.assertEqual((banner.title, banner.priority, banner.is_pinned, banner.event), ("جلسه", 5, True, event))

    def test_only_the_author_reaches_it(self):
        banner = self.own()
        names = ("announcement", "announcement_students", "announcement_exclude")
        for user in (self.other_supporter, self.teacher, self.colleague):
            self.login(user)
            for name in names:
                for method in ("get", "post"):
                    with self.subTest(user=user, page=name, method=method):
                        response = getattr(self.client, method)(url(name, banner.pk), self.data())
                        self.assertIn(response.status_code, (404, 405))
        self.login(self.supporter)
        self.assertEqual(self.client.get(url("announcement", banner.pk)).status_code, 200)
        banner.level = Announcement.Level.URGENT  # raised by an admin: out of the supporter's hands
        banner.save()
        self.assertEqual(self.client.get(url("announcement", banner.pk)).status_code, 404)
        self.assertContains(self.client.get(url("announcements")), "خارج از کلاس‌های فعلی شما")

    def test_a_teacher_has_no_announcement_pages(self):
        self.own(self.teacher)
        self.login(self.teacher)
        for name in ("announcements", "announcement_add"):
            self.assertEqual(self.client.get(url(name)).status_code, 404)
            self.assertEqual(self.client.post(url(name), self.data()).status_code, 404)
        self.assertNotContains(self.client.get(url("events")), url("announcements"))
        self.assertEqual(Announcement.objects.count(), 1)

    def test_the_student_list_reports_and_excludes(self):
        banner = self.own(requires_ack=True)
        self.login(self.supporter)
        self.assertContains(self.client.get(url("announcement_students", banner.pk)), "تأیید نکرده")
        self.client.post(url("announcement_exclude", banner.pk), {"action": "exclude", "student": self.student_a1.pk})
        self.assertFalse(self.sees(self.student_a1, banner))
        forged = {"action": "exclude", "student": self.student_a2.pk}
        self.assertEqual(self.client.post(url("announcement_exclude", banner.pk), forged).status_code, 404)


class AdminAuthorColumnTests(PanelPageBase, TestCase):
    """The admin's lists say who made each item, now that it isn't only admins; no query per row."""

    def test_the_lists_name_the_author(self):
        self.teacher.first_name, self.teacher.last_name = "معلم", "نمونه"
        self.teacher.save()
        make = {
            "onlineevent": lambda: self.own_event(),
            "announcement": lambda: make_announcement({"classes": [self.class_a1]}, created_by=self.teacher),
        }
        self.login(make_superuser())
        for name, make_one in make.items():
            with self.subTest(name):
                page = reverse(f"admin:online_classes_{name}_changelist")
                make_one()
                self.client.get(page)
                with CaptureQueriesContext(connection) as before:
                    self.assertContains(self.client.get(page), str(self.teacher))
                for _ in range(5):
                    make_one()
                with CaptureQueriesContext(connection) as after:
                    self.client.get(page)
                self.assertEqual(len(after), len(before))
