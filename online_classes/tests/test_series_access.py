"""
Series-level personal rows (Phase 2, D3): a row belongs to an event or to a
series; an occurrence's own row wins over its series' row, as a whole row; the
same pages, import and commands serve both owners.
"""

from datetime import timedelta
from io import BytesIO, StringIO
from unittest.mock import patch
from urllib.parse import urlencode

from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from openpyxl import load_workbook

from online_classes import audience, importer, selectors
from online_classes.importer import SESSION_KEY as IMPORT_SESSION_KEY
from online_classes.models import OnlineEvent, OnlineEventAccess
from online_classes.models.event import Tab
from online_classes.series import sync_series
from online_classes.testing import NOW, make_access, make_event, make_series

from .test_admin import AdminBase
from .test_crypto import NEW_KEY, OLD_KEY
from .test_importer import cells, xlsx
from .test_series import jdate
from .test_student_pages import ClockMixin as StudentClock

PERSONAL = OnlineEvent.AccessMode.PERSONAL
ROWS = reverse("admin:online_classes_onlineeventaccess_changelist")
ADD_ROW = reverse("admin:online_classes_onlineeventaccess_add")


def series_students(series):
    return reverse("admin:online_classes_onlineseries_students", args=[series.pk])


def event_students(event):
    return reverse("admin:online_classes_onlineevent_students", args=[event.pk])


class PersonalSeriesMixin:
    def make_personal_series(self):
        self.series = make_series(self.year, {"classes": [self.class_a1, self.class_a2]}, access_mode=PERSONAL)
        sync_series(self.series)
        self.first = self.series.occurrences.get(occurrence_date=jdate(16))
        self.second = self.series.occurrences.get(occurrence_date=jdate(18))


class ModelTests(AdminBase, PersonalSeriesMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.make_personal_series()

    def test_a_row_has_exactly_one_owner(self):
        for owners in ({"event": self.first, "series": self.series}, {}):
            with self.subTest(owners=list(owners)), self.assertRaises(IntegrityError), transaction.atomic():
                OnlineEventAccess.objects.create(student=self.student_a1, username="u", **owners)

    def test_one_row_per_student_and_owner(self):
        make_access(self.series, self.student_a1, username="u")
        make_access(self.first, self.student_a1, username="own")  # an occurrence's own row beside it is fine
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_access(self.series, self.student_a1, username="again")

    def test_rows_that_apply_and_which_one_wins(self):
        series_row = make_access(self.series, self.student_a1, username="series")
        own = make_access(self.first, self.student_a1, username="own")
        applying = OnlineEventAccess.objects.applying_to(self.first).filter(student=self.student_a1)
        self.assertEqual(list(applying.own_first()), [own, series_row])
        self.assertEqual(list(OnlineEventAccess.objects.applying_to(self.second)), [series_row])
        self.assertEqual(list(OnlineEventAccess.objects.applying_to(self.series)), [series_row])
        plain = make_event(access_mode=PERSONAL)
        self.assertEqual(list(OnlineEventAccess.objects.applying_to(plain)), [])


class StudentPageTests(StudentClock, PersonalSeriesMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.make_personal_series()

    def card_at(self, event):
        self.at(event.start)
        cards = {card.event.pk: card for card in selectors.event_cards(self.enrollment, Tab.TODAY)}
        return cards[event.pk]

    def test_a_series_row_serves_every_occurrence(self):
        make_access(self.series, self.student, username="weekly", password="weekly-pw", url="https://example.com/mine")
        for event in (self.first, self.second):
            card = self.card_at(event)
            self.assertTrue(card.has_row)
            self.assertEqual((card.username, card.password), ("weekly", "weekly-pw"))
            self.assertEqual(card.join_url, "https://example.com/mine")
        response = self.client.get(reverse("online_classes:online"))
        self.assertContains(response, "weekly-pw")

    def test_an_own_row_wins_as_a_whole_row(self):
        make_access(self.series, self.student, username="weekly", password="weekly-pw")
        make_access(self.first, self.student, username="makeup")
        card = self.card_at(self.first)
        self.assertEqual((card.username, card.password), ("makeup", ""), "never field by field")
        self.assertEqual(self.card_at(self.second).password, "weekly-pw")

    def test_another_students_series_row_is_never_used(self):
        make_access(self.series, self.student_a2, password="theirs")
        card = self.card_at(self.first)
        self.assertFalse(card.has_row)
        self.assertTrue(card.missing_row)

    def test_rows_cost_one_query(self):
        make_access(self.series, self.student, password="a")
        make_access(self.first, self.student, password="b")
        self.at(self.first.start)
        with self.assertNumQueries(2):  # events, then both kinds of row together
            selectors.event_cards(self.enrollment, Tab.UPCOMING)
        with self.assertNumQueries(2):
            selectors.event_cards(self.enrollment, Tab.TODAY)


class AdminTests(AdminBase, PersonalSeriesMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.make_personal_series()

    def test_counts_on_an_occurrence_include_the_series_rows(self):
        make_access(self.series, self.student_a1, password="x")
        make_access(self.first, self.student_a2, password="y")
        self.assertEqual(audience.breakdown(self.first, event=self.first).missing, 0)
        self.assertEqual(audience.breakdown(self.second, event=self.second).missing, 1)
        self.assertEqual(audience.breakdown(self.series, event=self.series).missing, 1, "an occurrence's row isn't the series'")

    def test_the_series_page_counts_rows_and_links_its_list_and_import(self):
        make_access(self.series, self.student_a1, password="x")
        page = self.client.get(reverse("admin:online_classes_onlineseries_change", args=[self.series.pk]))
        self.assertContains(page, f"{ROWS}?series__id__exact={self.series.pk}")
        self.assertContains(page, reverse("admin:online_classes_onlineseries_access_import", args=[self.series.pk]))
        rows = self.client.get(ROWS, {"series__id__exact": self.series.pk})
        self.assertContains(rows, "سری: کلاس هفتگی ریاضی")

    def test_add_a_series_row_from_its_list_and_come_back(self):
        listing = self.client.get(series_students(self.series))
        add_url = ADD_ROW + "?" + urlencode(
            {"series": self.series.pk, "student": self.student_a1.pk, "next": series_students(self.series)}
        )
        self.assertContains(listing, add_url.replace("&", "&amp;"))
        response = self.client.post(add_url, {"student": self.student_a1.pk, "password": "weekly-pw"})
        self.assertRedirects(response, series_students(self.series), fetch_redirect_response=False)
        row = OnlineEventAccess.objects.get()
        self.assertEqual((row.series, row.event), (self.series, None))
        self.assertEqual(row.read_secrets()["password"], "weekly-pw")

        again = self.client.post(add_url, {"student": self.student_a1.pk, "password": "x"})
        self.assertContains(again, "ردیف ثبت شده است")

    def test_a_series_row_listed_on_an_occurrence_returns_there(self):
        row = make_access(self.series, self.student_a1, password="x")
        listing = self.client.get(event_students(self.first))
        self.assertContains(listing, reverse("admin:online_classes_onlineeventaccess_change", args=[row.pk]))
        change = reverse("admin:online_classes_onlineeventaccess_change", args=[row.pk])
        back = self.client.post(change + "?" + urlencode({"next": event_students(self.first)}), {"note": "n"})
        self.assertRedirects(back, event_students(self.first), fetch_redirect_response=False)
        other = make_event(access_mode=PERSONAL)
        elsewhere = self.client.post(change + "?" + urlencode({"next": event_students(other)}), {"note": "n"})
        self.assertEqual(elsewhere.url, ROWS, "a list the row has nothing to do with is never a target")

    def test_a_branch_admin_sees_only_series_rows_inside_their_branches(self):
        inside = make_access(self.series, self.student_a1, password="x")
        other = make_series(self.year, {"classes": [self.class_b1]}, access_mode=PERSONAL, title="شعبه‌ی دیگر")
        outside = make_access(other, self.student_b1, password="y")
        self.branch_admin(self.branch_a)
        change = "admin:online_classes_onlineeventaccess_change"
        self.assertEqual(self.client.get(reverse(change, args=[inside.pk])).status_code, 200)
        self.assertNotEqual(self.client.get(reverse(change, args=[outside.pk])).status_code, 200)
        refused = self.client.get(ADD_ROW, {"series": other.pk, "student": self.student_b1.pk})
        self.assertIn(refused.status_code, (403, 404))

    def test_a_shared_series_takes_no_rows(self):
        shared = make_series(self.year, title="مشترک")
        self.assertEqual(self.client.get(ADD_ROW, {"series": shared.pk, "student": self.student_a1.pk}).status_code, 404)

    def test_clear_waits_for_the_last_occurrence(self):
        make_access(self.series, self.student_a1, password="x")
        own = make_access(self.first, self.student_a2, password="y")
        series_list = reverse("admin:online_classes_onlineseries_changelist")
        post = {"action": "clear_access_selected", "_selected_action": [self.series.pk], "confirm": "1"}
        self.client.post(series_list, post)
        self.assertEqual(self.series.access_rows.count(), 1, "not over yet")

        later = self.series.moments_on(jdate(30).togregorian())[1] + timedelta(minutes=1)
        with patch("django.utils.timezone.now", return_value=later):
            self.client.force_login(self.superuser)  # the session would have expired by then
            self.client.post(series_list, post)
        self.assertEqual(self.series.access_rows.count(), 0)
        self.assertTrue(OnlineEventAccess.objects.filter(pk=own.pk).exists(), "occurrences keep their own rows")


class ImportTests(AdminBase, PersonalSeriesMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.make_personal_series()
        self.url = reverse("admin:online_classes_onlineseries_access_import", args=[self.series.pk])

    def test_the_template_lists_the_series_audience(self):
        response = self.client.get(reverse("admin:online_classes_onlineseries_access_template", args=[self.series.pk]))
        self.assertEqual(response.status_code, 200)
        sheet = load_workbook(BytesIO(response.content)).active
        codes = {sheet.cell(row=row, column=1).value for row in range(2, sheet.max_row + 1)} - {None}
        self.assertEqual(codes, {self.student_a1.student_code, self.student_a2.student_code})

    def test_import_creates_series_rows(self):
        self.client.post(self.url, {"file": xlsx([cells(self.student_a1, password="pw-secret")])})
        response = self.client.post(self.url, {"confirm": "1"})
        self.assertRedirects(response, reverse("admin:online_classes_onlineseries_change", args=[self.series.pk]))
        row = OnlineEventAccess.objects.get()
        self.assertEqual(row.series, self.series)
        self.assertIsNone(row.event_id)
        self.assertNotIn(IMPORT_SESSION_KEY, self.client.session)

    def test_a_preview_sealed_for_an_event_never_confirms_on_a_series(self):
        user = self.superuser
        token = importer.seal(OnlineEvent(pk=self.series.pk), user, [], "f.xlsx")
        self.assertIsNone(importer.unseal(token, self.series, user))
        self.assertIsNotNone(importer.unseal(importer.seal(self.series, user, [], "f.xlsx"), self.series, user))

    def test_shared_series_have_no_import(self):
        shared = make_series(self.year, title="مشترک")
        url = reverse("admin:online_classes_onlineseries_access_import", args=[shared.pk])
        self.assertEqual(self.client.get(url).status_code, 404)


class ReencryptTests(AdminBase, PersonalSeriesMixin, TestCase):
    def test_series_rows_are_rewritten_too(self):
        self.make_personal_series()
        with override_settings(ONLINE_ACCESS_KEYS=[OLD_KEY]):
            row = make_access(self.series, self.student_a1, password="weekly-pw")
        with override_settings(ONLINE_ACCESS_KEYS=[NEW_KEY, OLD_KEY]):
            out = StringIO()
            call_command("reencrypt_online_access", "--apply", stdout=out)
            self.assertIn("rewritten=1", out.getvalue())
        with override_settings(ONLINE_ACCESS_KEYS=[NEW_KEY]):
            row.refresh_from_db()
            self.assertEqual(row.read_secrets()["password"], "weekly-pw")
