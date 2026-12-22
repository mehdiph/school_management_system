"""
Personal access rows in the panels (Phase 2, Part B, D18, D22): who can get a
row, the Excel import, and that nothing stored is ever shown again, whatever
permissions the author has.
"""

import logging
from io import BytesIO

from django.contrib.auth.models import Permission
from django.test import TestCase
from openpyxl import load_workbook

from core.testing import make_enrollment, make_student
from online_classes import importer
from online_classes.importer import SESSION_KEY
from online_classes.models import OnlineEventAccess
from online_classes.series import sync_series
from online_classes.testing import make_access, make_series

from .. import changes
from .test_importer import cells, xlsx
from .test_manage import PERSONAL, PanelPageBase, url

SECRETS = ("p-secret", "c-secret", "x-secret")


class AccessBase(PanelPageBase):
    def setUp(self):
        super().setUp()
        self.event = self.own_event(access_mode=PERSONAL, join_url="")
        self.login(self.teacher)

    def make_row(self, student=None, event=None):
        return make_access(
            event or self.event, student or self.student_a1, username="user-1", password="p-secret",
            access_code="c-secret", url="https://meet.example/x-secret",
        )

    def data(self, **overrides):
        return {"url": "", "username": "", "password": "", "access_code": "", "note": "", **overrides}


class AccessRowTests(AccessBase, TestCase):
    def test_adding_a_row(self):
        response = self.client.post(
            url("event_access_add", self.event.pk), self.data(student=self.student_a1.pk, password="p-secret")
        )
        self.assertRedirects(response, url("event_students", self.event.pk))
        row = OnlineEventAccess.objects.get()
        self.assertEqual((row.event, row.student, row.updated_by), (self.event, self.student_a1, self.teacher))
        self.assertEqual(row.read_secrets()["password"], "p-secret")
        self.assertTrue(self.event.changes.filter(kind=changes.Kind.ACCESS).exists())

    def test_only_a_student_of_the_audience_without_a_row(self):
        excluded = make_student()
        make_enrollment(excluded, self.class_a1)
        self.event.excluded_students.add(excluded)
        self.make_row()
        page = self.client.get(url("event_access_add", self.event.pk))
        self.assertFalse(page.context["form"].fields["student"].queryset.exists())
        for student in (self.student_a1, self.student_a2, self.student_b1, excluded):
            with self.subTest(student=student):
                response = self.client.post(
                    url("event_access_add", self.event.pk), self.data(student=student.pk, password="new")
                )
                self.assertIn("student", response.context["form"].errors)
                self.assertNotContains(response, student.user.get_full_name() + " (")
        self.assertEqual(OnlineEventAccess.objects.count(), 1)

    def test_forged_owner_fields_are_ignored(self):
        other = self.own_event(self.colleague, access_mode=PERSONAL, join_url="")
        self.client.post(url("event_access_add", self.event.pk), self.data(
            student=self.student_a1.pk, password="p", event=other.pk, series=1, updated_by=self.colleague.pk,
        ))
        self.assertEqual(OnlineEventAccess.objects.get().event, self.event)

    def test_a_blank_field_keeps_what_is_stored(self):
        row = self.make_row()
        page = self.client.get(url("event_access", self.event.pk, row.pk))
        self.assertContains(page, "ثبت شده")
        for secret in SECRETS:
            self.assertNotContains(page, secret)
        response = self.client.post(
            url("event_access", self.event.pk, row.pk),
            self.data(username="user-2", student=self.student_b1.pk),
        )
        self.assertEqual(response.status_code, 302)
        row = OnlineEventAccess.objects.get()
        self.assertEqual((row.student, row.username), (self.student_a1, "user-2"))
        self.assertEqual(row.read_secrets()["password"], "p-secret")

    def test_forged_row_ids_are_404(self):
        """Another event's row, a colleague's, a series' row, and one of a student no longer in the audience."""

        second = self.own_event(access_mode=PERSONAL, join_url="")
        colleagues = self.own_event(self.colleague, access_mode=PERSONAL, join_url="")
        series = make_series(self.year, {"classes": [self.class_a1]}, access_mode=PERSONAL, join_url="", created_by=self.teacher)
        sync_series(series)
        rows = [self.make_row(event=second), self.make_row(event=colleagues), self.make_row(event=series),
                self.make_row(self.student_b1)]
        for row in rows:
            for method in ("get", "post"):
                with self.subTest(row=row.owner, method=method):
                    response = getattr(self.client, method)(
                        url("event_access", self.event.pk, row.pk), self.data(password="stolen")
                    )
                    self.assertEqual(response.status_code, 404)
        for owner, row in ((colleagues, rows[1]), (series.occurrences.first(), rows[2])):
            self.assertEqual(self.client.get(url("event_access", owner.pk, row.pk)).status_code, 404)
        for row in OnlineEventAccess.objects.all():
            self.assertEqual(row.read_secrets()["password"], "p-secret")

    def test_only_for_personal_events(self):
        shared = self.own_event()
        for name in ("event_access_add", "event_access_template", "event_access_import"):
            self.assertEqual(self.client.get(url(name, shared.pk)).status_code, 404)

    def test_the_platforms_domains_apply(self):
        self.platform.allowed_domains = "allowed.example"
        self.platform.save()
        response = self.client.post(url("event_access_add", self.event.pk), self.data(
            student=self.student_a1.pk, url="https://elsewhere.example/x",
        ))
        self.assertIn("url", response.context["form"].errors)


class SecretsStayHiddenTests(AccessBase, TestCase):
    def test_no_page_shows_a_secret_whatever_the_permissions(self):
        """``view_access_secret``, staff and superuser change nothing here (D18)."""

        row = self.make_row()
        self.teacher.is_staff = self.teacher.is_superuser = True
        self.teacher.save()
        self.teacher.user_permissions.set(Permission.objects.filter(codename="view_access_secret"))
        self.login(self.teacher)
        event = self.event.pk
        pages = [
            url("events"), url("event", event), url("event_students", event), url("event_access", event, row.pk),
            url("event_access_add", event), url("event_access_import", event), url("reports"), url("report_event", event),
        ]
        for page in pages:
            with self.subTest(page):
                response = self.client.get(page)
                self.assertEqual(response.status_code, 200)
                for value in (*SECRETS, row.password_encrypted, row.url_encrypted, row.access_code_encrypted):
                    self.assertNotContains(response, value)
        for page in (url("event_students", event), url("report_event", event)):
            self.assert_not_in_book(self.client.get(page + "?export=xlsx").content, SECRETS)
        self.assert_not_in_book(self.client.get(url("event_access_template", event)).content, (*SECRETS, "user-1"))

    def assert_not_in_book(self, content, values):
        text = " ".join(str(c.value) for sheet in load_workbook(BytesIO(content)) for row in sheet for c in row)
        for value in values:
            self.assertNotIn(value, text)

    def test_the_template_has_no_national_codes(self):
        self.student_a1.user.national_code = "0012345679"
        self.student_a1.user.save()
        content = self.client.get(url("event_access_template", self.event.pk)).content
        self.assert_not_in_book(content, ["0012345679"])
        names = [row[0].value for row in load_workbook(BytesIO(content)).active.iter_rows(min_row=2)]
        self.assertIn(self.student_a1.student_code, names)

    def test_messages_and_logs_hold_no_secret(self):
        with self.assertLogs(level=logging.DEBUG) as logs:
            logging.getLogger("online_classes").debug("start")
            response = self.client.post(url("event_access_add", self.event.pk), self.data(
                student=self.student_a1.pk, password="p-secret", url="https://meet.example/x-secret",
            ), follow=True)
        logged = " ".join(record.getMessage() for record in logs.records if not record.name.startswith("django.db"))
        for secret in SECRETS:
            self.assertNotContains(response, secret)
            self.assertNotIn(secret, logged)


class PanelImportTests(AccessBase, TestCase):
    def setUp(self):
        super().setUp()
        self.page_url = url("event_access_import", self.event.pk)

    def upload(self, *rows):
        return self.client.post(self.page_url, {"file": xlsx(list(rows))})

    def test_preview_then_confirm(self):
        response = self.upload(cells(self.student_a1, password="p-secret", url="https://meet.example/x-secret"))
        self.assertTrue(response.context["plan"].is_valid)
        for secret in SECRETS:
            self.assertNotContains(response, secret)
            self.assertNotIn(secret, str(dict(self.client.session)))
        self.assertFalse(OnlineEventAccess.objects.exists())
        response = self.client.post(self.page_url, {"confirm": "1"})
        self.assertRedirects(response, url("event_students", self.event.pk))
        row = OnlineEventAccess.objects.get()
        self.assertEqual((row.event, row.student, row.updated_by), (self.event, self.student_a1, self.teacher))
        self.assertNotIn(SESSION_KEY, self.client.session)

    def test_a_code_outside_the_audience_reads_like_an_unknown_one(self):
        """A code must not reveal whose it is, even of another class of the same teacher (D22)."""

        for student in (self.student_a2, self.student_b1):
            student.user.first_name, student.user.last_name = "نام", "پنهان"
            student.user.national_code = f"00123456{student.pk % 90 + 10}"
            student.user.save()
            for by in ({"code": student.student_code}, {"code": "", "national": student.user.national_code}):
                with self.subTest(student=student, by=by):
                    response = self.upload(cells(password="p", **by))
                    self.assertNotContains(response, "پنهان")
                    row = response.context["plan"].rows[0]
                    self.assertIsNone(row.student)
                    self.assertEqual(row.warnings, [])
                    unknown = self.upload(cells(password="p", **{k: v and "9999999999" for k, v in by.items()}))
                    known_text, unknown_text = row.errors, unknown.context["plan"].rows[0].errors
                    value = student.student_code if by["code"] else student.user.national_code
                    self.assertEqual([e.replace(value, "9999999999") for e in known_text], unknown_text)
        self.assertEqual(self.client.post(self.page_url, {"confirm": "1"}).status_code, 200)
        self.assertFalse(OnlineEventAccess.objects.exists())

    def test_a_superuser_with_the_role_gets_no_more(self):
        self.teacher.is_superuser = True
        self.teacher.save()
        response = self.upload(cells(self.student_b1, password="p"))
        self.assertFalse(response.context["plan"].is_valid)

    def test_a_preview_belongs_to_its_event_and_author(self):
        self.upload(cells(self.student_a1, password="p"))
        second = self.own_event(access_mode=PERSONAL, join_url="")
        response = self.client.post(url("event_access_import", second.pk), {"confirm": "1"})
        self.assertContains(response, "منقضی شده")
        self.upload(cells(self.student_a1, password="p"))
        token = self.client.session[SESSION_KEY]
        self.assertIsNone(importer.unseal(token, self.event, self.colleague))
        self.assertFalse(OnlineEventAccess.objects.exists())

    def test_the_scope_is_checked_again_on_confirm(self):
        self.upload(cells(self.student_a1, password="p"))
        self.event.classes.set([self.class_b1])
        self.assertEqual(self.client.post(self.page_url, {"confirm": "1"}).status_code, 404)
        self.event.classes.set([self.class_a1])
        self.upload(cells(self.student_a1, password="p"))
        self.event.excluded_students.add(self.student_a1)
        self.assertFalse(self.client.post(self.page_url, {"confirm": "1"}).context["plan"].is_valid)
        self.assertFalse(OnlineEventAccess.objects.exists())
