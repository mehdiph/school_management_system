"""
«ورود» through our own URL (Phase 2, D13) and the open report (D14).
"""

import logging
from datetime import timedelta
from io import BytesIO

from django.contrib.auth.models import Permission
from django.contrib.messages import get_messages
from django.test import TestCase
from django.urls import reverse
from openpyxl import load_workbook

from online_classes.models import OnlineEvent, OnlineEventOpen
from online_classes.testing import NOW, make_access, make_event

from .test_admin import AdminBase
from .test_student_pages import ONLINE, ClockMixin, join_url

PERSONAL = OnlineEvent.AccessMode.PERSONAL
INFO = OnlineEvent.AccessMode.INFO
ROOM = "https://example.com/room-xyz"
MINE = "https://example.com/personal-link-abc"


class _Capture(logging.Handler):
    def __init__(self):
        super().__init__(level=logging.DEBUG)
        self.records = []

    def emit(self, record):
        self.records.append(record.getMessage())


class JoinTests(ClockMixin, TestCase):
    def go(self, event, **params):
        return self.client.get(join_url(event), params)

    def refused_with(self, event, message, **params):
        response = self.go(event, **params)
        self.assertRedirects(response, ONLINE, fetch_redirect_response=False)
        # Earlier refusals' messages are still queued (no redirect was followed): this one is the last.
        self.assertEqual([m.message for m in get_messages(response.wsgi_request)][-1], message)
        self.assertFalse(OnlineEventOpen.objects.exists(), "a refusal is never an open")

    def test_redirects_to_the_link_with_safe_headers_and_counts(self):
        event = make_event(start_at=NOW - timedelta(minutes=1), join_url=ROOM)
        response = self.go(event)
        self.assertEqual((response.status_code, response["Location"]), (302, ROOM))
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(response["Referrer-Policy"], "no-referrer")
        opened = OnlineEventOpen.objects.get()
        self.assertEqual((opened.event, opened.student, opened.count), (event, self.student, 1))
        self.assertEqual(opened.first_opened_at, NOW)

        self.at(NOW + timedelta(minutes=5))
        self.go(event)
        opened.refresh_from_db()
        self.assertEqual(opened.count, 2)
        self.assertEqual((opened.first_opened_at, opened.last_opened_at), (NOW, NOW + timedelta(minutes=5)))

    def test_a_personal_link_never_appears_in_our_pages_urls_or_logs(self):
        event = make_event(access_mode=PERSONAL, start_at=NOW - timedelta(minutes=1), join_url="")
        make_access(event, self.student, url=MINE, password="pw")
        capture = _Capture()
        root = logging.getLogger()
        root.addHandler(capture)
        previous = root.level
        root.setLevel(logging.DEBUG)
        try:
            page = self.page()
            response = self.go(event)
        finally:
            root.removeHandler(capture)
            root.setLevel(previous)
        self.assertNotContains(page, "personal-link-abc")
        self.assertContains(page, f'href="{join_url(event)}"')
        self.assertEqual(response["Location"], MINE)
        self.assertNotIn("personal-link-abc", join_url(event))
        self.assertFalse([line for line in capture.records if "personal-link-abc" in line])

    def test_outside_the_audience_or_without_an_enrolment_is_a_404(self):
        theirs = make_event({"classes": [self.class_b1]}, start_at=NOW - timedelta(minutes=1))
        self.assertEqual(self.go(theirs).status_code, 404)
        hidden = make_event(start_at=NOW - timedelta(minutes=1), is_active=False)
        self.assertEqual(self.go(hidden).status_code, 404)
        mine = make_event(start_at=NOW - timedelta(minutes=1))
        type(self.enrollment).objects.filter(pk=self.enrollment.pk).update(status="withdrawn")
        self.assertEqual(self.go(mine).status_code, 404)
        self.assertFalse(OnlineEventOpen.objects.exists())

    def test_reasons(self):
        soon = make_event(join_url=ROOM)
        self.refused_with(soon, "زمان ورود به این کلاس هنوز نرسیده است.")
        ended = make_event(start_at=NOW - timedelta(hours=2), end_at=NOW - timedelta(hours=1))
        self.refused_with(ended, "این کلاس تمام شده است.")
        cancelled = make_event(start_at=NOW - timedelta(minutes=1), status=OnlineEvent.Status.CANCELLED, status_note="x")
        self.refused_with(cancelled, "این کلاس لغو شده است.")
        postponed = make_event(status=OnlineEvent.Status.POSTPONED, status_note="x")
        self.refused_with(postponed, "این کلاس به تعویق افتاده است؛ زمان جدید اعلام می‌شود.")
        missing = make_event(access_mode=PERSONAL, start_at=NOW - timedelta(minutes=1), join_url="")
        self.refused_with(missing, "لینک شما هنوز ثبت نشده؛ با مدرسه تماس بگیرید.")
        info = make_event(access_mode=INFO, start_at=NOW - timedelta(minutes=1))
        self.refused_with(info, "این برنامه لینک ورود ندارد.")

    def test_the_word_follows_the_event_type(self):
        exam = make_event(event_type="exam", start_at=NOW - timedelta(hours=2), end_at=NOW - timedelta(hours=1))
        self.refused_with(exam, "این آزمون تمام شده است.")

    def test_the_test_link_follows_the_credentials_window_and_is_not_counted(self):
        event = make_event(access_mode=PERSONAL, credentials_lead_hours=24, join_url="")
        make_access(event, self.student, url=MINE, password="pw")
        response = self.go(event, test="1")
        self.assertEqual(response["Location"], MINE)
        self.assertFalse(OnlineEventOpen.objects.exists())
        self.refused_with(event, "زمان ورود به این کلاس هنوز نرسیده است.")

        early = make_event(access_mode=PERSONAL, start_at=NOW + timedelta(days=3), join_url="")
        make_access(early, self.student, url=MINE, password="pw")
        self.refused_with(early, "زمان ورود به این کلاس هنوز نرسیده است.", test="1")

    def test_only_students(self):
        event = make_event(start_at=NOW - timedelta(minutes=1))
        self.client.logout()
        response = self.go(event)
        self.assertNotIn("example.com", response.get("Location", ""))
        self.assertFalse(OnlineEventOpen.objects.exists())


class OpenReportTests(AdminBase, TestCase):
    def setUp(self):
        super().setUp()
        self.event = make_event({"branches": [self.branch_a, self.branch_b]}, start_at=NOW - timedelta(minutes=1))
        OnlineEventOpen.objects.create(
            event=self.event, student=self.student_a1, first_opened_at=NOW, last_opened_at=NOW, count=3
        )
        OnlineEventOpen.objects.create(
            event=self.event, student=self.student_b1, first_opened_at=NOW, last_opened_at=NOW
        )
        self.page = reverse("admin:online_classes_onlineevent_change", args=[self.event.pk])
        self.students = reverse("admin:online_classes_onlineevent_students", args=[self.event.pk])

    def test_counts_on_the_event_page(self):
        response = self.client.get(self.page)
        self.assertContains(response, "۲ باز کرده")
        self.assertContains(response, "۱ باز نکرده")
        self.assertContains(response, "باز کردن لینک به معنی حضور در کلاس نیست.")

    def test_the_list_filters_and_shows_the_counter(self):
        opened = self.client.get(self.students, {"tracked": "done"})
        self.assertContains(opened, self.student_a1.user.get_full_name())
        self.assertNotContains(opened, self.student_a2.user.get_full_name())
        self.assertContains(opened, "<td>۳</td>")
        not_opened = self.client.get(self.students, {"tracked": "not"})
        self.assertContains(not_opened, self.student_a2.user.get_full_name())
        self.assertNotContains(not_opened, self.student_a1.user.get_full_name())

    def test_the_excel_export_keeps_the_filters(self):
        response = self.client.get(self.students, {"tracked": "done", "export": "xlsx"})
        self.assertEqual(response["Content-Type"], "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        sheet = load_workbook(BytesIO(response.content)).active
        names = [sheet.cell(row=row, column=1).value for row in range(2, 4)]
        self.assertEqual(set(names), {self.student_a1.user.get_full_name(), self.student_b1.user.get_full_name()})
        self.assertEqual(sheet.cell(row=1, column=7).value, "تعداد")

    def test_a_name_never_becomes_a_formula(self):
        user = self.student_a1.user
        user.first_name = "=HYPERLINK(1)"
        user.save()
        response = self.client.get(self.students, {"tracked": "done", "export": "xlsx"})
        cell = next(
            c for c in load_workbook(BytesIO(response.content)).active["A"] if c.value and "HYPERLINK" in str(c.value)
        )
        self.assertEqual(cell.data_type, "s")

    def test_needs_the_permission_and_stays_in_the_branches(self):
        user = self.branch_admin(self.branch_a)  # every model permission, so take the report's away first
        user.user_permissions.remove(Permission.objects.get(codename="view_open_report"))
        response = self.client.get(self.page)
        self.assertNotContains(response, "?tracked=done")
        export = self.client.get(self.students, {"tracked": "done", "export": "xlsx"})
        self.assertNotEqual(export.get("Content-Type"), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

        user.user_permissions.add(Permission.objects.get(codename="view_open_report"))
        user = type(user).objects.get(pk=user.pk)
        self.client.force_login(user)
        response = self.client.get(self.page)
        self.assertContains(response, "۱ باز کرده", msg_prefix="branch a only")
        export = self.client.get(self.students, {"tracked": "done", "export": "xlsx"})
        sheet = load_workbook(BytesIO(export.content)).active
        self.assertEqual(sheet.cell(row=2, column=1).value, self.student_a1.user.get_full_name())
        self.assertNotEqual(sheet.cell(row=3, column=1).value, self.student_b1.user.get_full_name())

    def test_info_only_events_have_no_report(self):
        info = make_event(access_mode=INFO)
        response = self.client.get(reverse("admin:online_classes_onlineevent_change", args=[info.pk]))
        self.assertNotContains(response, "?tracked=done")
