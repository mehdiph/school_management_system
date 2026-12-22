"""The author's own student list in the panels: who is named, exclusions (D24), the open report and Excel (D23, D26)."""

from io import BytesIO

from django.test import TestCase
from openpyxl import load_workbook

from core.testing import make_enrollment, make_student
from online_classes.models import OnlineEventOpen
from online_classes.testing import NOW, make_access

from .test_manage import PERSONAL, PanelPageBase, url


class StudentListPageTests(PanelPageBase, TestCase):
    def setUp(self):
        super().setUp()
        self.event = self.own_event()
        self.login(self.teacher)
        self.page_url = url("event_students", self.event.pk)
        self.name(self.student_a1, "سارا", "احمدی")

    def name(self, student, first, last, national_code=None):
        student.user.first_name, student.user.last_name = first, last
        student.user.national_code = national_code or student.user.national_code
        student.user.save()

    def names(self, response):
        return [line["enrollment"].student for line in response.context["lines"]]

    def test_lists_the_audience_with_the_open_report(self):
        OnlineEventOpen.objects.create(
            event=self.event, student=self.student_a1, first_opened_at=NOW, last_opened_at=NOW, count=3
        )
        response = self.client.get(self.page_url)
        self.assertEqual(self.names(response), [self.student_a1])
        self.assertContains(response, "سارا احمدی")
        self.assertContains(response, "باز کرده")
        self.assertContains(response, "باز کردن لینک به معنی حضور در کلاس نیست.")
        self.assertEqual(self.names(self.client.get(self.page_url + "?tracked=not")), [])

    def test_national_codes_are_nowhere(self):
        self.name(self.student_a1, "سارا", "احمدی", national_code="0012345679")
        self.assertNotContains(self.client.get(self.page_url), "0012345679")
        self.assertEqual(self.names(self.client.get(self.page_url + "?q=0012345679")), [])
        self.assertEqual(self.names(self.client.get(self.page_url + f"?q={self.student_a1.student_code}")), [self.student_a1])
        book = load_workbook(BytesIO(self.client.get(self.page_url + "?export=xlsx").content))
        cells = [str(cell.value) for row in book.active for cell in row]
        self.assertIn("سارا احمدی", cells)
        self.assertNotIn("کد ملی", cells)
        self.assertNotIn("0012345679", cells)

    def test_a_forged_class_filter_adds_nobody(self):
        response = self.client.get(self.page_url + f"?class={self.class_b1.pk}")
        self.assertEqual(self.names(response), [self.student_a1])

    def test_stored_details_are_named_never_shown(self):
        self.event.access_mode = PERSONAL
        self.event.save()
        make_access(self.event, self.student_a1, username="u-secret", password="p-secret", url="https://x.example/s-secret")
        response = self.client.get(self.page_url)
        self.assertContains(response, "رمز")
        for value in ("u-secret", "p-secret", "s-secret"):
            self.assertNotContains(response, value)

    # ----------------------------------------------------------- exclusions

    def post(self, student, action="exclude", **extra):
        return self.client.post(
            url("event_exclude", self.event.pk) + extra.get("query", ""), {"student": getattr(student, "pk", student), "action": action}
        )

    def test_excluding_and_bringing_back(self):
        response = self.post(self.student_a1, query="?q=x")
        self.assertRedirects(response, self.page_url + "?q=x")
        self.assertFalse(self.sees(self.student_a1, self.event))
        page = self.client.get(self.page_url)
        self.assertEqual(self.names(page), [])
        self.assertContains(page, "برگرداندن")
        self.post(self.student_a1, "restore")
        self.assertTrue(self.sees(self.student_a1, self.event))
        self.assertNotContains(self.client.get(self.page_url), "برگرداندن")

    def test_only_a_student_of_the_audience_can_be_excluded(self):
        for student in (self.student_a2, self.student_b1, 10**9, 10**30, "", "x", "-1"):
            with self.subTest(student=student):
                self.assertEqual(self.post(student).status_code, 404)
        self.assertFalse(self.event.excluded_students.exists())

    def test_others_excluded_are_never_named_and_cannot_be_brought_back(self):
        """Added by an admin, or moved to another class since: not named, and a posted id is a 404."""

        moved = make_student()
        enrollment = make_enrollment(moved, self.class_a1)
        self.name(moved, "مریم", "جابه‌جا")
        self.name(self.student_b1, "نیما", "شعبه‌ی‌دیگر")
        self.event.excluded_students.add(self.student_a1, self.student_b1, moved)
        self.assertContains(self.client.get(self.page_url), "مریم")
        enrollment.school_class = self.class_a2  # still a class of this teacher, but not of the event
        enrollment.save()

        page = self.client.get(self.page_url)
        self.assertEqual([e.student for e in page.context["excluded"]], [self.student_a1])
        self.assertNotContains(page, "مریم")
        self.assertNotContains(page, "نیما")
        for student in (self.student_b1, moved, self.student_a2):
            with self.subTest(student=student):
                self.assertEqual(self.post(student, "restore").status_code, 404)
        self.assertEqual(set(self.event.excluded_students.all()), {self.student_a1, self.student_b1, moved})

    def test_someone_who_left_the_school_is_not_named(self):
        self.event.excluded_students.add(self.student_a1)
        self.student_a1.enrollments.update(status="withdrawn")
        self.assertNotContains(self.client.get(self.page_url), "سارا")
        self.assertEqual(self.post(self.student_a1, "restore").status_code, 404)

    def test_an_unknown_action_or_a_get_changes_nothing(self):
        self.assertEqual(self.post(self.student_a1, "delete").status_code, 404)
        self.assertEqual(self.client.get(url("event_exclude", self.event.pk)).status_code, 405)
        self.assertFalse(self.event.excluded_students.exists())

    def test_the_page_does_not_grow_with_students(self):
        self.client.get(self.page_url)  # the first request of a session also stores its branch
        with self.assertNumQueries(self.QUERIES):
            self.client.get(self.page_url)
        for _ in range(12):
            make_enrollment(make_student(), self.class_a1)
        for student in [make_student() for _ in range(5)]:
            make_enrollment(student, self.class_a1)
            self.event.excluded_students.add(student)
        with self.assertNumQueries(self.QUERIES):
            self.client.get(self.page_url)

    QUERIES = 19
