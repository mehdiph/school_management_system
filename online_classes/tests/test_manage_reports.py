"""
«گزارش کلاس‌های من» (Phase 2, Part B, D28): reports on items someone else made,
for the author's own classes only, read-only, and never anything else about
the item. Which items count is tested in ``test_permissions``.
"""

from io import BytesIO

from django.test import TestCase
from openpyxl import load_workbook

from core.testing import make_class_subject, make_enrollment, make_student
from online_classes.models import AnnouncementAck, OnlineEvent, OnlineEventOpen
from online_classes.series import sync_series
from online_classes.testing import NOW, make_access, make_announcement, make_event, make_series

from .test_manage import PERSONAL, PanelPageBase, url


class ReportPageTests(PanelPageBase, TestCase):
    def setUp(self):
        super().setUp()
        for student, name in ((self.student_a1, "سارا"), (self.student_a2, "آرش"), (self.student_b1, "نیما")):
            student.user.first_name = name
            student.user.save()

    def students_of(self, response):
        return {line["enrollment"].student for line in response.context["lines"]}

    def test_an_admins_event_shows_only_their_own_classes(self):
        event = make_event()  # the whole school
        for student in (self.student_a1, self.student_b1):
            OnlineEventOpen.objects.create(event=event, student=student, first_opened_at=NOW, last_opened_at=NOW, count=1)
        self.login(self.supporter)
        self.assertContains(self.client.get(url("reports")), url("report_event", event.pk))
        page = self.client.get(url("report_event", event.pk))
        self.assertEqual(self.students_of(page), {self.student_a1})
        self.assertEqual((page.context["counts"].total, page.context["counts"].done), (1, 1))
        self.assertNotContains(page, "نیما")
        self.assertNotContains(page, "آرش")

    def test_excel_has_only_their_own_classes(self):
        event = make_event()
        self.login(self.supporter)
        for query in ("?export=xlsx", f"?export=xlsx&class={self.class_b1.pk}", "?export=xlsx&q=نیما"):
            with self.subTest(query):
                book = load_workbook(BytesIO(self.client.get(url("report_event", event.pk) + query).content))
                text = " ".join(str(cell.value) for row in book.active for cell in row)
                self.assertNotIn("نیما", text)
                self.assertNotIn("آرش", text)
                self.assertNotIn("کد ملی", text)

    def test_forged_filters_add_nobody(self):
        event = make_event()
        self.login(self.supporter)
        for query in (f"?class={self.class_b1.pk}", f"?class={self.class_a2.pk}", "?access=with", "?branch=1"):
            with self.subTest(query):
                page = self.client.get(url("report_event", event.pk) + query)
                self.assertEqual(self.students_of(page), {self.student_a1})
        self.assertEqual(self.students_of(self.client.get(url("report_event", event.pk) + "?q=نیما")), set())

    def test_forged_ids_are_404(self):
        elsewhere = make_event({"classes": [self.class_b1]})
        hidden = make_event({"classes": [self.class_a1]}, is_active=False)
        art = make_event({"classes": [self.class_a1]}, subject=self.art)
        maths_in_a2 = make_event({"classes": [self.class_a2]}, subject=self.maths)
        for user, items in (
            (self.teacher, (elsewhere, hidden, art, maths_in_a2)),
            (self.supporter, (elsewhere, hidden, maths_in_a2)),
        ):
            self.login(user)
            for pk in [item.pk for item in items] + [10**9]:
                for query in ("", "?export=xlsx"):
                    with self.subTest(user=user, pk=pk, query=query):
                        self.assertEqual(self.client.get(url("report_event", pk) + query).status_code, 404)

    def test_a_teacher_sees_a_subjects_event_only_where_they_teach_it(self):
        both = make_event({"classes": [self.class_a1, self.class_a2]}, subject=self.maths)
        neither = make_event({"classes": [self.class_a1, self.class_a2]})
        self.login(self.teacher)
        self.assertEqual(self.students_of(self.client.get(url("report_event", both.pk))), {self.student_a1})
        self.assertEqual(
            self.students_of(self.client.get(url("report_event", neither.pk))), {self.student_a1, self.student_a2}
        )
        make_class_subject(self.class_a2, self.maths, self.assignment)
        self.assertEqual(
            self.students_of(self.client.get(url("report_event", both.pk))), {self.student_a1, self.student_a2}
        )

    def test_a_series_occurrence_and_its_rows(self):
        series = make_series(self.year, {"classes": [self.class_a1]}, access_mode=PERSONAL, join_url="")
        sync_series(series)
        make_access(series, self.student_a1, username="u-secret", password="p-secret", url="https://x.example/s-secret")
        occurrence = OnlineEvent.objects.filter(series=series).first()
        self.login(self.supporter)
        page = self.client.get(url("report_event", occurrence.pk))
        self.assertEqual(self.students_of(page), {self.student_a1})
        self.assertIsNone(page.context["event"])
        for text in ("secret", "اطلاعات ورود", "نشان نده", "برگرداندن"):
            self.assertNotContains(page, text)

    def test_nothing_else_about_the_item_is_on_the_pages(self):
        event = make_event({"classes": [self.class_a1]}, join_url="https://meet.example/private-room", description="یادداشت مدرسه")
        event.excluded_students.add(self.student_a1)
        other = make_student()
        make_enrollment(other, self.class_a1)
        self.login(self.supporter)
        for page in (self.client.get(url("reports")), self.client.get(url("report_event", event.pk))):
            self.assertNotContains(page, "private-room")
            self.assertNotContains(page, url("event", event.pk) + '"')
            self.assertNotContains(page, "سارا")
            self.assertNotContains(page, 'method="post" action="/online')

    def test_the_reports_cannot_write(self):
        """Seeing an item here opens none of its own pages, and the reports take only GET."""

        event = make_event({"classes": [self.class_a1]}, created_by=self.colleague)
        self.login(self.supporter)
        self.assertEqual(self.client.get(url("report_event", event.pk)).status_code, 200)
        self.assertEqual(self.client.post(url("report_event", event.pk), {"action": "exclude"}).status_code, 405)
        self.assertEqual(self.client.post(url("reports")).status_code, 405)
        for name in ("event", "event_students"):
            self.assertEqual(self.client.get(url(name, event.pk)).status_code, 404)
        forged = {"action": "exclude", "student": self.student_a1.pk}
        self.assertEqual(self.client.post(url("event_exclude", event.pk), forged).status_code, 404)
        self.assertFalse(event.excluded_students.exists())

    def test_an_information_only_event_has_a_list_and_no_report(self):
        event = make_event({"classes": [self.class_a1]}, access_mode=OnlineEvent.AccessMode.INFO, join_url="")
        self.login(self.supporter)
        page = self.client.get(url("report_event", event.pk) + "?export=xlsx")
        self.assertContains(page, "فقط اطلاع‌رسانی")

    def test_acknowledgements_are_for_supporters(self):
        banner = make_announcement(requires_ack=True)
        plain = make_announcement()
        for student in (self.student_a1, self.student_b1):
            AnnouncementAck.objects.create(announcement=banner, student=student, acknowledged_at=NOW)
        self.login(self.supporter)
        self.assertContains(self.client.get(url("reports") + "?about=announcement"), url("report_announcement", banner.pk))
        page = self.client.get(url("report_announcement", banner.pk))
        self.assertEqual(self.students_of(page), {self.student_a1})
        self.assertEqual(page.context["counts"].done, 1)
        self.assertEqual(self.client.get(url("report_announcement", plain.pk)).status_code, 404)
        self.login(self.teacher)
        self.assertEqual(self.client.get(url("report_announcement", banner.pk)).status_code, 404)
        self.assertNotContains(self.client.get(url("reports") + "?about=announcement"), banner.title)

    def test_the_list_does_not_grow_with_items(self):
        self.login(self.teacher)
        make_event({"classes": [self.class_a1]}, class_subject=self.maths_a1)
        self.client.get(url("reports"))
        with self.assertNumQueries(self.LIST_QUERIES):
            self.client.get(url("reports"))
        for _ in range(12):
            make_event({"classes": [self.class_a1]}, class_subject=self.maths_a1)
        with self.assertNumQueries(self.LIST_QUERIES):
            self.client.get(url("reports"))

    LIST_QUERIES = 16
