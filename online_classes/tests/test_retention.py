"""
Clearing personal access data (Phase 3, §2): what counts as ended (D7), what
is cleared and what stays (D9, D10), and the ``clear_online_access`` command.
"""

from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse

from online_classes import services
from online_classes.models import OnlineEvent, OnlineEventAccess
from online_classes.series import has_ended, sync_series
from online_classes.testing import NOW, make_access, make_event, make_series

from .test_admin import EVENTS, AdminBase
from .test_series import jdate

PERSONAL = OnlineEvent.AccessMode.PERSONAL
Status = OnlineEvent.Status
SERIES = reverse("admin:online_classes_onlineseries_changelist")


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
