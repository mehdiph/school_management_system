"""«متوجه شدم» on banners that ask for it, and its report (Phase 2, D15)."""

from django.contrib.auth.models import Permission
from django.test import TestCase, override_settings
from django.urls import reverse

from online_classes import selectors
from online_classes.models import Announcement, AnnouncementAck, AnnouncementDismissal
from online_classes.testing import NOW, make_announcement

from .test_admin import AdminBase
from .test_student_pages import DASHBOARD, ClockMixin

URGENT = Announcement.Level.URGENT


def ack_url(item):
    return reverse("online_classes:acknowledge_announcement", args=[item.pk])


def dismiss_url(item):
    return reverse("online_classes:dismiss_announcement", args=[item.pk])


class AckTests(ClockMixin, TestCase):
    def test_a_banner_waiting_for_ack_cannot_be_closed(self):
        item = make_announcement(requires_ack=True)
        page = self.client.get(DASHBOARD)
        self.assertContains(page, "متوجه شدم")
        self.assertContains(page, ack_url(item))
        self.assertNotContains(page, dismiss_url(item))
        self.assertEqual(self.client.post(dismiss_url(item)).status_code, 403)
        self.assertFalse(AnnouncementDismissal.objects.exists())

    def test_ack_closes_a_dismissible_banner_and_is_idempotent(self):
        item = make_announcement(requires_ack=True, title="جلسه‌ی اولیا")
        self.assertRedirects(self.client.post(ack_url(item)), DASHBOARD, fetch_redirect_response=False)
        self.client.post(ack_url(item))
        self.assertEqual(AnnouncementAck.objects.filter(announcement=item, student=self.student).count(), 1)
        self.assertTrue(AnnouncementDismissal.objects.filter(announcement=item, student=self.student).exists())
        self.assertNotContains(self.client.get(DASHBOARD), "جلسه‌ی اولیا")

    def test_an_urgent_banner_stays_and_says_so(self):
        item = make_announcement(requires_ack=True, level=URGENT, title="فوری")
        self.client.post(ack_url(item))
        page = self.client.get(DASHBOARD)
        self.assertContains(page, "فوری")
        self.assertContains(page, "تأیید شد")
        self.assertNotContains(page, ack_url(item))
        self.assertNotContains(page, dismiss_url(item))

    def test_partial_post_and_refusals(self):
        item = make_announcement(requires_ack=True)
        self.assertEqual(self.client.post(ack_url(item) + "?partial=1").status_code, 204)
        self.assertEqual(self.client.get(ack_url(item)).status_code, 405)
        plain = make_announcement()
        self.assertEqual(self.client.post(ack_url(plain)).status_code, 404)
        theirs = make_announcement({"classes": [self.class_b1]}, requires_ack=True)
        self.assertEqual(self.client.post(ack_url(theirs)).status_code, 404)
        self.assertFalse(AnnouncementAck.objects.filter(announcement__in=[plain, theirs]).exists())

    @override_settings(ANNOUNCEMENT_MAX_VISIBLE=3)
    def test_waiting_banners_come_right_after_urgent_ones(self):
        for index in range(3):
            make_announcement(is_pinned=True, priority=9, title=f"سنجاق {index}")
        urgent = make_announcement(level=URGENT, title="فوری")
        waiting = make_announcement(requires_ack=True, title="منتظر تأیید")
        titles = [banner.announcement.title for banner in selectors.banners(self.enrollment)]
        self.assertEqual(titles[:2], [urgent.title, waiting.title], "the cap can't hide it")

        AnnouncementAck.objects.create(announcement=waiting, student=self.student, acknowledged_at=NOW)
        AnnouncementDismissal.objects.create(announcement=urgent, student=self.student)
        titles = [banner.announcement.title for banner in selectors.banners(self.enrollment)]
        self.assertNotIn(waiting.title, titles[:2])

    def test_banners_still_cost_one_query(self):
        for index in range(4):
            make_announcement(requires_ack=index % 2 == 0, title=f"a{index}")
        with self.assertNumQueries(1):
            selectors.banners(self.enrollment)


class AckReportTests(AdminBase, TestCase):
    def setUp(self):
        super().setUp()
        self.item = make_announcement({"branches": [self.branch_a, self.branch_b]}, requires_ack=True)
        AnnouncementAck.objects.create(announcement=self.item, student=self.student_a1, acknowledged_at=NOW)
        AnnouncementAck.objects.create(announcement=self.item, student=self.student_b1, acknowledged_at=NOW)
        self.page = reverse("admin:online_classes_announcement_change", args=[self.item.pk])
        self.students = reverse("admin:online_classes_announcement_students", args=[self.item.pk])

    def test_counts_list_and_excel(self):
        response = self.client.get(self.page)
        self.assertContains(response, "۲ تأیید کرده")
        self.assertContains(response, "۱ تأیید نکرده")
        listing = self.client.get(self.students, {"tracked": "not"})
        self.assertContains(listing, self.student_a2.user.get_full_name())
        self.assertNotContains(listing, self.student_a1.user.get_full_name())
        export = self.client.get(self.students, {"export": "xlsx"})
        self.assertIn("acks-announcement", export["Content-Disposition"])

    def test_needs_the_permission_and_stays_in_the_branches(self):
        user = self.branch_admin(self.branch_a)
        user.user_permissions.remove(Permission.objects.get(codename="view_open_report"))
        self.assertNotContains(self.client.get(self.page), "?tracked=done")
        user.user_permissions.add(Permission.objects.get(codename="view_open_report"))
        self.client.force_login(type(user).objects.get(pk=user.pk))
        self.assertContains(self.client.get(self.page), "۱ تأیید کرده")

    def test_no_report_without_requires_ack(self):
        plain = make_announcement()
        response = self.client.get(reverse("admin:online_classes_announcement_change", args=[plain.pk]))
        self.assertNotContains(response, "?tracked=done")
