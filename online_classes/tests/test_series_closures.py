"""
Occurrences follow the school calendar's closures (Phase 2, D4 as changed at
approval, D5): «تعطیل رسمی» cancels; «تعطیلی غیرمنتظره» cancels only with the
series' ``cancel_on_unplanned``; a closure of part of the audience only warns;
bell-scoped closures are ignored; a status set by hand is never touched.
Every calendar write path reaches the occurrences through ``closures_synced``.
"""

import pathlib
from io import StringIO
from unittest.mock import MagicMock

import jdatetime
from django.core.management import call_command
from django.test import TestCase

from academic_calendar import services as calendar
from academic_calendar.importer import ImportPlan, ImportRow
from academic_calendar.models import CalendarEvent
from academic_calendar.signals import closures_synced
from core.testing import make_bell, make_calendar_event
from online_classes.models import OnlineEvent
from online_classes.series import future_report, sync_series

from .test_series import ClockMixin, jdate, make_series

OFFICIAL = CalendarEvent.EventType.OFFICIAL_HOLIDAY
UNPLANNED = CalendarEvent.EventType.UNPLANNED_CLOSURE
CANCELLED = OnlineEvent.Status.CANCELLED
SCHEDULED = OnlineEvent.Status.SCHEDULED


class ClosureTests(ClockMixin, TestCase):
    def setUp(self):
        super().setUp()
        # Branch A only: classes a1 and a2.
        self.series = make_series(self.year, {"branches": [self.branch_a]})
        sync_series(self.series)

    def on(self, day):
        return self.series.occurrences.get(occurrence_date=jdate(day))

    def close(self, day, event_type=OFFICIAL, **scope):
        event, _ = calendar.create_closure(
            academic_year=self.year, title=f"تعطیلی {day}", start_date=jdate(day), event_type=event_type, **scope
        )
        return event

    def test_an_official_closure_cancels_and_deactivating_it_restores(self):
        closure = self.close(16)
        event = self.on(16)
        self.assertEqual(event.status, CANCELLED)
        self.assertEqual(event.status_note, "تعطیلی 16")
        self.assertEqual(event.closure, closure)
        self.assertEqual(self.on(18).status, SCHEDULED)

        calendar.deactivate_event(closure)
        event = self.on(16)
        self.assertEqual(event.status, SCHEDULED)
        self.assertEqual(event.status_note, "")
        self.assertIsNone(event.closure)

    def test_an_unplanned_closure_does_not_cancel_by_default(self):
        self.close(16, event_type=UNPLANNED)
        self.assertEqual(self.on(16).status, SCHEDULED)
        held = future_report(self.series).held
        self.assertEqual([note.day for note in held], [jdate(16).togregorian()])

    def test_an_unplanned_closure_cancels_with_the_option(self):
        self.series.cancel_on_unplanned = True
        self.series.save()
        self.close(16, event_type=UNPLANNED)
        self.assertEqual(self.on(16).status, CANCELLED)

    def test_the_option_turned_on_later_applies_on_the_next_sync(self):
        self.close(16, event_type=UNPLANNED)
        self.series.cancel_on_unplanned = True
        self.series.save()
        sync_series(self.series)
        self.assertEqual(self.on(16).status, CANCELLED)

    def test_a_closure_whose_type_changes_moves_its_occurrences(self):
        closure = self.close(16, event_type=UNPLANNED)
        self.assertEqual(self.on(16).status, SCHEDULED)
        closure.event_type = OFFICIAL
        closure.save()
        calendar.sync_event(closure)  # what the admin's save does
        self.assertEqual(self.on(16).status, CANCELLED)
        closure.event_type = UNPLANNED
        closure.save()
        calendar.sync_event(closure)
        self.assertEqual(self.on(16).status, SCHEDULED)

    def test_an_edited_range_moves_the_cancellation(self):
        closure = self.close(16)
        previous = (closure.start_date, closure.end_date)
        closure.start_date = closure.end_date = jdate(18)
        closure.save()
        calendar.sync_event(closure, previous_range=previous)
        self.assertEqual(self.on(16).status, SCHEDULED)
        self.assertEqual(self.on(18).status, CANCELLED)

    def test_an_imported_closure_cancels(self):
        row = ImportRow(number=2, cells={}, title="برف", event_type=OFFICIAL, start_date=jdate(23), end_date=jdate(23))
        calendar.import_events(ImportPlan(academic_year=self.year, rows=[row]))
        self.assertEqual(self.on(23).status, CANCELLED)

    def test_a_partial_closure_keeps_the_occurrence_and_warns_with_its_type(self):
        for event_type in (OFFICIAL, UNPLANNED):
            with self.subTest(event_type):
                closure = self.close(16, event_type=event_type, grades=[self.grade_1])  # a1 only, not a2
                self.assertEqual(self.on(16).status, SCHEDULED)
                partial = future_report(self.series).partial
                self.assertEqual([(note.closure, note.type_label) for note in partial], [(closure, closure.get_event_type_display())])
                calendar.deactivate_event(closure)

    def test_a_closure_of_another_branch_changes_nothing(self):
        self.close(16, branches=[self.branch_b])
        self.assertEqual(self.on(16).status, SCHEDULED)
        self.assertEqual(future_report(self.series).notes, [])

    def test_a_bell_scoped_closure_is_ignored(self):
        self.close(16, bells=[make_bell(1)])
        self.assertEqual(self.on(16).status, SCHEDULED)
        self.assertEqual(future_report(self.series).notes, [])

    def test_a_status_set_by_hand_is_never_changed(self):
        event = self.on(16)
        event.status_by_hand = True
        event.save()
        closure = self.close(16)
        self.assertEqual(self.on(16).status, SCHEDULED)

        OnlineEvent.objects.filter(pk=event.pk).update(status_by_hand=False)
        calendar.sync_event(closure)
        self.assertEqual(self.on(16).status, CANCELLED)
        OnlineEvent.objects.filter(pk=event.pk).update(status_by_hand=True)
        calendar.deactivate_event(closure)
        self.assertEqual(self.on(16).status, CANCELLED, "set by hand since: stays")

    def test_closures_never_reach_thursday_or_friday(self):
        series = make_series(self.year, weekdays="56")
        sync_series(series)
        make_calendar_event(self.year, jdate(14), jdate(15), title="تعطیل")
        calendar.sync_cancelled_sessions(jdate(14), jdate(15), academic_year=self.year)
        self.assertEqual(
            set(series.occurrences.filter(occurrence_date__in=[jdate(14), jdate(15)]).values_list("status", flat=True)),
            {SCHEDULED},
        )

    def test_started_occurrences_never_change(self):
        series = make_series(self.year, weekdays="3", start_time=self._time(9), end_time=self._time(11))
        sync_series(series)
        self.close(12)
        self.assertEqual(series.occurrences.get(occurrence_date=jdate(12)).status, SCHEDULED)

    @staticmethod
    def _time(hour):
        from datetime import time

        return time(hour, 0)

    def test_the_calendar_command_and_its_dry_run(self):
        make_calendar_event(self.year, jdate(16), title="تعطیل")
        call_command("sync_calendar_sessions", "--dry-run", stdout=StringIO())
        self.assertEqual(self.on(16).status, SCHEDULED, "a dry run rolls back both")
        call_command("sync_calendar_sessions", stdout=StringIO())
        self.assertEqual(self.on(16).status, CANCELLED)

    def test_the_series_command_applies_closures_too(self):
        make_calendar_event(self.year, jdate(16), title="تعطیل")  # saved without any sync
        self.assertEqual(self.on(16).status, SCHEDULED)
        call_command("sync_online_series", stdout=StringIO())
        self.assertEqual(self.on(16).status, CANCELLED)


class SignalTests(ClockMixin, TestCase):
    def test_a_timetable_only_resync_sends_nothing_and_a_closure_sync_does(self):
        receiver = MagicMock()
        closures_synced.connect(receiver, dispatch_uid="test-receiver")
        self.addCleanup(closures_synced.disconnect, dispatch_uid="test-receiver")

        calendar.sync_cancelled_sessions(jdate(1), jdate(30), class_subjects=[1])
        receiver.assert_not_called()
        calendar.sync_cancelled_sessions(jdate(1), jdate(30), academic_year=self.year)
        receiver.assert_called_once()
        self.assertEqual(receiver.call_args.kwargs["academic_year"], self.year)

    def test_the_calendar_app_never_imports_online_classes(self):
        root = pathlib.Path(calendar.__file__).parent
        for path in root.rglob("*.py"):
            with self.subTest(str(path.relative_to(root))):
                self.assertNotIn("online_classes", path.read_text(encoding="utf-8"))
