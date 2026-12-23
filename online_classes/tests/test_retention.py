"""
Clearing personal access data (Phase 3, §2): what counts as ended (D7), what
is cleared and what stays (D9, D10), and the ``clear_online_access`` command.
"""

from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.urls import reverse

from core.moments import to_utc
from online_classes import audience, changes, reports, selectors, services
from online_classes.importer import validate
from online_classes.manage_forms import AccessForm
from online_classes.models import OnlineEvent, OnlineEventAccess, OnlineEventChange, OnlineEventOpen
from online_classes.models.access import CLEARED_FIELDS
from online_classes.models.event import Tab
from online_classes.series import has_ended, sync_series
from online_classes.testing import NOW, make_access, make_event, make_series

from .test_admin import EVENTS, AdminBase, reveal
from .test_crypto import NEW_KEY, OLD_KEY
from .test_importer import cells
from .test_series import jdate

PERSONAL = OnlineEvent.AccessMode.PERSONAL
Status = OnlineEvent.Status
SERIES = reverse("admin:online_classes_onlineseries_changelist")
ADD_ROW = reverse("admin:online_classes_onlineeventaccess_add")
DAYS = settings.ONLINE_ACCESS_RETENTION_DAYS
SECRETS = {"url": "https://x.example/s-secret", "username": "u-secret", "password": "p-secret", "access_code": "c-secret", "note": "n-secret"}


class EndedTests(AdminBase, TestCase):
    """An active postponed event isn't over, whatever its stored time says; a cancelled or inactive one is (D7)."""

    def past_event(self, **fields):
        event = make_event(access_mode=PERSONAL, start_at=NOW - timedelta(hours=3), **fields)
        make_access(event, self.student_a1, password="pw")
        return event

    def test_which_events_have_ended(self):
        ended = [
            self.past_event(), self.past_event(status=Status.CANCELLED), self.past_event(is_active=False),
            self.past_event(status=Status.POSTPONED, is_active=False),
        ]
        waiting = [self.past_event(status=Status.POSTPONED), make_event(access_mode=PERSONAL)]
        for event in ended + waiting:
            with self.subTest(status=event.status, active=event.is_active):
                self.assertEqual(event.has_ended_at(NOW), event in ended)
        self.assertEqual(set(OnlineEvent.objects.not_ended(NOW)), set(waiting))
        self.assertTrue(ended[0].has_ended_at(ended[0].end), "exactly at the end")
        self.assertFalse(ended[0].has_ended_at(ended[0].end - timedelta(seconds=1)))

    def test_the_service_and_the_admin_action_keep_a_postponed_events_rows(self):
        postponed, held = self.past_event(status=Status.POSTPONED), self.past_event()
        self.assertEqual(services.clear_access_rows([postponed]), 0)
        post = {"action": "clear_access_selected", "_selected_action": [postponed.pk, held.pk]}
        page = self.client.post(EVENTS, post)
        self.assertEqual(page.context["events"], [held])
        self.assertContains(page, "به تعویق افتاده است و دست نمی‌خورد")
        self.client.post(EVENTS, {**post, "confirm": "1"})
        self.assertEqual((postponed.access_rows.count(), held.access_rows.count()), (1, 0))

    def test_a_series_waits_for_its_postponed_occurrence(self):
        series = make_series(self.year, access_mode=PERSONAL)
        sync_series(series)
        make_access(series, self.student_a1, password="pw")
        occurrence = series.occurrences.get(occurrence_date=jdate(16))
        OnlineEvent.objects.filter(pk=occurrence.pk).update(status=Status.POSTPONED)
        over = series.moments_on(jdate(30).togregorian())[1] + timedelta(minutes=1)
        self.assertFalse(has_ended(series, over))
        post = {"action": "clear_access_selected", "_selected_action": [series.pk], "confirm": "1"}
        with patch("django.utils.timezone.now", return_value=over):
            self.client.force_login(self.superuser)
            self.client.post(SERIES, post)
        self.assertTrue(OnlineEventAccess.objects.of(series).exists())
        for change in ({"status": Status.CANCELLED}, {"status": Status.POSTPONED, "is_active": False}):
            OnlineEvent.objects.filter(pk=occurrence.pk).update(**change)
            self.assertTrue(has_ended(series, over), change)


def run(*args):
    out = StringIO()
    call_command("clear_online_access", *args, stdout=out, no_color=True)
    return out.getvalue()


class RetentionBase(AdminBase):
    def event_ended(self, days, **fields):
        end = NOW - timedelta(days=days)
        return make_event(access_mode=PERSONAL, start_at=end - timedelta(hours=1), end_at=end, **fields)

    def row(self, owner, student=None, **fields):
        return make_access(owner, student or self.student_a1, **{**SECRETS, **fields})

    def is_cleared(self, row):
        row.refresh_from_db()
        blank = not any(getattr(row, name) for name in CLEARED_FIELDS)
        self.assertEqual(blank, row.is_cleared, "emptied and marked together, or neither")
        return blank


class CommandTests(RetentionBase, TestCase):
    def test_the_limit_to_the_second(self):
        due, early = self.row(self.event_ended(DAYS)), self.row(self.event_ended(DAYS - 1))
        almost = self.event_ended(DAYS)
        OnlineEvent.objects.filter(pk=almost.pk).update(end_at=to_utc(NOW - timedelta(days=DAYS) + timedelta(seconds=1)))
        almost = self.row(almost)
        out = run("--apply")
        self.assertEqual([self.is_cleared(row) for row in (due, early, almost)], [True, False, False])
        self.assertIn(f"event={due.event_id} ended=2026-10-04 rows=1", out)
        self.assertIn("events=1 series=0 rows cleared=1", out)

    def test_cancelled_and_inactive_events_too_but_not_postponed_ones(self):
        rows = {
            name: self.row(self.event_ended(DAYS + 5, **fields)) for name, fields in {
                "cancelled": {"status": Status.CANCELLED}, "inactive": {"is_active": False},
                "inactive postponed": {"status": Status.POSTPONED, "is_active": False},
                "postponed": {"status": Status.POSTPONED},
            }.items()
        }
        out = run("--apply")
        self.assertEqual({name for name, row in rows.items() if not self.is_cleared(row)}, {"postponed"})
        self.assertIn(f"not cleared, postponed with no new date: event={rows['postponed'].event_id} rows=1", out)

    def test_dry_run_writes_nothing_and_a_second_run_clears_nothing(self):
        row = self.row(self.event_ended(DAYS + 1))
        before = OnlineEventAccess.objects.values().get()
        out = run()
        self.assertIn("rows would be cleared=1", out)
        self.assertIn("Dry run", out)
        self.assertEqual(OnlineEventAccess.objects.values().get(), before)
        run("--apply")
        cleared = OnlineEventAccess.objects.values().get()
        self.assertIn("events=0 series=0 rows cleared=0", run("--apply"))
        self.assertEqual(OnlineEventAccess.objects.values().get(), cleared)
        self.assertEqual({key for key in before if before[key] != cleared[key]}, {*CLEARED_FIELDS, "cleared_at"})
        self.assertTrue(self.is_cleared(row))

    def test_the_output_has_no_name_and_no_value(self):
        self.student_a1.user.first_name = "سارا"
        self.student_a1.user.save()
        self.row(self.event_ended(DAYS + 1, title="آزمون محرمانه"))
        for args in ((), ("--apply",)):
            out = run(*args)
            for text in ("secret", "سارا", "محرمانه"):
                self.assertNotIn(text, out)

    def test_opens_links_and_the_change_log_stay(self):
        event = self.event_ended(DAYS + 1, join_url="https://x.example/shared")
        row = self.row(event)
        changes.record_access(row, user=self.superuser)
        OnlineEventOpen.objects.create(event=event, student=self.student_a1, first_opened_at=NOW, last_opened_at=NOW, count=3)
        logged = list(OnlineEventChange.objects.values())
        run("--apply")
        self.assertEqual(list(OnlineEventChange.objects.values()), logged)
        self.assertEqual(OnlineEventOpen.objects.get().count, 3)
        event.refresh_from_db()
        self.assertEqual(event.join_url, "https://x.example/shared")

    def test_a_series_waits_for_its_last_session_and_sessions_go_alone(self):
        series = make_series(self.year, access_mode=PERSONAL, join_url="")
        sync_series(series)
        first, last = series.occurrences.order_by("start_at").first(), series.occurrences.order_by("start_at").last()
        weekly, own_first, own_last = self.row(series), self.row(first), self.row(last)
        for moment, expected in (
            (first.end + timedelta(days=DAYS), [False, True, False]),
            (last.end + timedelta(days=DAYS, seconds=-1), [False, True, False]),
            (last.end + timedelta(days=DAYS), [True, True, True]),
        ):
            with patch("django.utils.timezone.now", return_value=moment):
                out = run("--apply")
            self.assertEqual([self.is_cleared(row) for row in (weekly, own_first, own_last)], expected)
        self.assertIn(f"series={series.pk} ended=2026-11-21 rows=1", out)

    def test_a_series_waits_for_a_session_moved_later_or_postponed(self):
        series = make_series(self.year, access_mode=PERSONAL, join_url="")
        sync_series(series)
        weekly, session = self.row(series), series.occurrences.first()
        over = series.moments_on(jdate(30).togregorian())[1] + timedelta(days=DAYS + 1)
        for fields in ({"end_at": to_utc(over)}, {"status": Status.POSTPONED}):
            before = {name: to_utc(session.end_at) if name == "end_at" else getattr(session, name) for name in fields}
            OnlineEvent.objects.filter(pk=session.pk).update(**fields)
            with self.subTest(fields), patch("django.utils.timezone.now", return_value=over):
                out = run("--apply")
                self.assertFalse(self.is_cleared(weekly))
                self.assertEqual(f"postponed with no new date: event={session.pk} series={series.pk} rows=0" in out, "status" in fields)
            OnlineEvent.objects.filter(pk=session.pk).update(**before)
        with patch("django.utils.timezone.now", return_value=over):
            run("--apply")
        self.assertTrue(self.is_cleared(weekly))

    def test_a_series_without_any_session_waits_for_its_end_date(self):
        series = make_series(self.year, access_mode=PERSONAL, join_url="", weekdays="6", start_date=jdate(16), end_date=jdate(18))
        self.assertEqual(list(series.dates()), [])
        self.assertFalse(has_ended(series))
        self.assertTrue(has_ended(series, series.moments_on(jdate(18).togregorian())[1]))

    def test_asked_again_under_the_lock(self):
        event = self.event_ended(DAYS + 1)
        row = self.row(event)
        OnlineEvent.objects.filter(pk=event.pk).update(end_at=to_utc(NOW + timedelta(days=1)))
        self.assertEqual(services.clear_access(event, services.retention_cutoff()), 0)
        self.assertFalse(self.is_cleared(row))

    def test_the_setting_decides(self):
        row = self.row(self.event_ended(2))
        with override_settings(ONLINE_ACCESS_RETENTION_DAYS=-1), self.assertRaises(ImproperlyConfigured):
            run("--apply")
        with override_settings(ONLINE_ACCESS_RETENTION_DAYS=2):
            run("--apply")
        self.assertTrue(self.is_cleared(row))


class ClearedRowTests(RetentionBase, TestCase):
    """A cleared row counts as no row, except in the report of an event that is over (D9)."""

    def setUp(self):
        super().setUp()
        self.event = self.event_ended(DAYS + 1)
        self.cleared = self.row(self.event)
        run("--apply")
        self.cleared.refresh_from_db()

    def reschedule(self):
        """The event is held again, an hour from now."""

        self.event.start_at, self.event.end_at = NOW + timedelta(hours=1), NOW + timedelta(hours=2)
        self.event.save()

    def test_the_database_refuses_anything_in_between(self):
        rows = OnlineEventAccess.objects.filter(pk=self.cleared.pk)
        for fields in ({"username": "u"}, {"note": "n"}, {"password_encrypted": "x"}, {"cleared_at": None}):
            with self.subTest(fields), self.assertRaises(IntegrityError), transaction.atomic():
                rows.update(**fields)

    def test_the_report_of_an_event_that_is_over(self):
        counts = audience.breakdown(self.event, event=self.event)
        self.assertEqual((counts.with_row, counts.missing), (1, 2))
        students = reverse("admin:online_classes_onlineevent_students", args=[self.event.pk])
        self.assertContains(self.client.get(students), "داشت؛ در ۱۲ آبان ۱۴۰۵ پاک شد")
        self.assertEqual(len(self.client.get(students, {"access": "with"}).context["lines"]), 1)
        self.assertContains(self.client.get(EVENTS), "۰")
        page = self.client.get(reverse("admin:online_classes_onlineeventaccess_changelist"))
        self.assertContains(page, "پاک‌شده در")

    def test_no_row_once_the_event_is_held_again(self):
        self.reschedule()
        self.assertEqual(audience.breakdown(self.event, event=self.event).missing, 3)
        self.assertEqual(services.missing_access(self.event).count(), 3)
        lines = reports.StudentList(self.event, {}, event=self.event).context()["lines"]
        self.assertEqual([line["row"] for line in lines], [None] * 3)
        from student.selectors import current_enrollment
        card = selectors.event_cards(current_enrollment(self.student_a1), Tab.TODAY)[0]
        self.assertTrue(card.missing_row)

    def assertFilledAgain(self, **expected):
        row = OnlineEventAccess.objects.get(event=self.event, student=self.student_a1)
        self.assertEqual((row.pk, row.cleared_at), (self.cleared.pk, None))
        for name, value in expected.items():
            self.assertEqual(getattr(row, name), value)

    def test_the_admins_add_page_fills_it_again(self):
        self.reschedule()
        data = {"student": self.student_a1.pk, "username": "new", "password": "pw"}
        response = self.client.post(f"{ADD_ROW}?event={self.event.pk}&student={self.student_a1.pk}", data)
        self.assertEqual(response.status_code, 302)
        self.assertFilledAgain(username="new", note="", updated_by=self.superuser)
        self.assertEqual(OnlineEventChange.objects.get(kind="access").student, self.student_a1)

    def test_the_panel_form_offers_and_fills_it_again(self):
        self.reschedule()
        blank = AccessForm(event=self.event, request=None)
        self.assertIn(self.student_a1, blank.fields["student"].queryset)
        form = AccessForm({"student": self.student_a1.pk, "username": "new"}, event=self.event, request=None)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertTrue(form.changes_way_in)
        form.save()
        self.assertFilledAgain(username="new")

    def test_a_note_alone_does_not_fill_it(self):
        form = AccessForm({"note": "یادداشت"}, instance=self.cleared, event=self.event, request=None)
        self.assertFalse(form.is_valid())

    def test_an_import_counts_it_as_a_new_row(self):
        plan = validate([cells(self.student_a1, password="pw")], self.event, self.superuser)
        self.assertFalse(plan.rows[0].is_update)
        self.assertEqual(services.save_access_import(plan, user=self.superuser), (1, 0))
        self.assertFilledAgain(username="")
        self.assertEqual(self.cleared.pk, OnlineEventAccess.objects.get().pk)

    def test_an_import_with_only_a_note_is_refused(self):
        plan = validate([cells(self.student_a1, note="یادداشت")], self.event, self.superuser)
        self.assertFalse(plan.is_valid)

    def test_a_cleared_own_row_gives_way_to_the_series_row(self):
        series = make_series(self.year, access_mode=PERSONAL, join_url="")
        sync_series(series)
        session = series.occurrences.order_by("start_at").first()
        own = self.row(session)
        OnlineEventAccess.objects.filter(pk=own.pk).update(cleared_at=NOW, **{name: "" for name in CLEARED_FIELDS})
        weekly = make_access(series, self.student_a1, username="weekly")
        line = next(
            line for line in reports.StudentList(session, {}, event=session).context()["lines"]
            if line["enrollment"].student == self.student_a1
        )
        self.assertEqual(line["row"], weekly)
        OnlineEventChange.objects.all().delete()
        changes.record_access(weekly)
        self.assertTrue(OnlineEventChange.objects.filter(event=session, student=self.student_a1).exists())

    def test_reencryption_passes_over_it(self):
        with override_settings(ONLINE_ACCESS_KEYS=[NEW_KEY, OLD_KEY]):
            call_command("reencrypt_online_access", "--apply", stdout=StringIO())
        self.assertTrue(self.is_cleared(self.cleared))

    def test_the_reveal_page_has_nothing_to_show(self):
        page = self.client.post(reveal(self.cleared.pk))
        self.assertContains(page, "پاک شد")
        self.assertNotContains(page, "secret")

    def test_the_reveal_page_opens_for_a_series_row(self):
        series = make_series(self.year, access_mode=PERSONAL, join_url="")
        row = make_access(series, self.student_a1, password="weekly-pw")
        self.assertContains(self.client.get(reveal(row.pk)), series.title)
        self.assertContains(self.client.post(reveal(row.pk)), "weekly-pw")
