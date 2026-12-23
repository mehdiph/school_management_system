"""
Weekly online classes (Phase 2, §1): a series generates concrete occurrences,
and the school calendar's closures cancel or restore them.

* ``sync_series(series)`` makes the series' occurrences match it (D1, D2):
  creates the dates that haven't ended yet, updates the future occurrences
  nobody edited on their own, deactivates future ones whose date dropped out,
  then applies closures. Started occurrences never change. Idempotent: a
  second run changes nothing.
* ``sync_closures(start, end, academic_year)`` applies closures to the
  occurrences of a date range; the calendar's ``closures_synced`` signal calls
  it, so ``academic_calendar`` never imports this app (D4).

Closure rule (D4, D5): a whole-day closure (no bell scope) that covers every
class the occurrence's audience reaches cancels it, if its type applies:
«تعطیل رسمی» always, «تعطیلی غیرمنتظره» only with ``cancel_on_unplanned``. A
closure covering only part of the audience leaves it scheduled and is
reported. An occurrence whose status was set by hand is never touched; one
cancelled by a closure is restored when no applying closure covers it.
"""

from dataclasses import dataclass, field
from datetime import date

import jdatetime
from django.db import transaction
from django.utils import timezone

from academic_calendar.models import CalendarEvent
from academic_calendar.services import Closures
from core.moments import as_datetime, to_utc
from school.models import SchoolClass

from . import audience, changes
from .models import OnlineEvent, OnlineSeries

STATUS_NOTE_MAX = OnlineEvent._meta.get_field("status_note").max_length


def _gregorian(value):
    return value.togregorian() if hasattr(value, "togregorian") else value


def _jalali(value):
    return jdatetime.date.fromgregorian(date=value) if isinstance(value, date) else value


@dataclass
class ClosureNote:
    """A closure on an occurrence's date that didn't cancel it: partial, or unplanned with the option off."""

    day: date
    closure: CalendarEvent
    partial: bool

    @property
    def type_label(self):
        return self.closure.get_event_type_display()


@dataclass
class SyncReport:
    created: int = 0
    updated: int = 0
    deactivated: int = 0
    cancelled: int = 0
    restored: int = 0
    #: Partly covered dates, and unplanned closures held anyway (D4).
    notes: list = field(default_factory=list)
    #: Detached future occurrences whose date is no longer in the series (D2): kept, for the admin to decide.
    detached_dropped: list = field(default_factory=list)
    #: ``(event, before)`` for every occurrence written; already in the change log (§3) when returned.
    changes: list = field(default_factory=list)

    @property
    def partial(self):
        return [note for note in self.notes if note.partial]

    @property
    def held(self):
        """Unplanned closures covering the whole audience on a series without ``cancel_on_unplanned``."""

        return [note for note in self.notes if not note.partial]

    @property
    def changed_anything(self):
        return bool(self.created or self.updated or self.deactivated or self.cancelled or self.restored)

    def __add__(self, other):
        return SyncReport(
            created=self.created + other.created,
            updated=self.updated + other.updated,
            deactivated=self.deactivated + other.deactivated,
            cancelled=self.cancelled + other.cancelled,
            restored=self.restored + other.restored,
            notes=self.notes + other.notes,
            detached_dropped=self.detached_dropped + other.detached_dropped,
            changes=self.changes + other.changes,
        )


# ----------------------------------------------------------------------
# Series -> occurrences
# ----------------------------------------------------------------------

def _detail_attnames():
    return [OnlineEvent._meta.get_field(name).attname for name in OnlineEvent.DETAIL_FIELDS]


def snapshot(event):
    """What an occurrence looks like now: its details, moments and status, for comparing after a write."""

    values = {name: getattr(event, name) for name in _detail_attnames()}
    values.update(
        start_at=to_utc(event.start_at), end_at=to_utc(event.end_at),
        status=event.status, status_note=event.status_note, is_active=event.is_active,
    )
    return values


def _copy_details(series, event):
    for name in _detail_attnames():
        setattr(event, name, getattr(series, name))


def _copy_targets(series, events):
    """Gives ``events`` the series' audience, rewriting only the rows that differ: two queries per target at most."""

    if not events:
        return
    ids = [event.pk for event in events]
    for event in events:
        event.is_whole_school = series.is_whole_school
    OnlineEvent.objects.filter(pk__in=ids).exclude(is_whole_school=series.is_whole_school).update(
        is_whole_school=series.is_whole_school
    )
    for name in audience.ALL_TARGET_FIELDS:
        through = getattr(OnlineEvent, name).through
        column = getattr(OnlineEvent, name).field.m2m_reverse_name()  # e.g. "branch_id"
        wanted = set(getattr(series, name).values_list("pk", flat=True))
        stored = {}
        for event_id, target_id in through.objects.filter(onlineevent_id__in=ids).values_list(
            "onlineevent_id", column
        ):
            stored.setdefault(event_id, set()).add(target_id)
        stale = [pk for pk in ids if stored.get(pk, set()) != wanted]
        if not stale:
            continue
        through.objects.filter(onlineevent_id__in=stale).delete()
        through.objects.bulk_create(
            [through(onlineevent_id=pk, **{column: target}) for pk in stale for target in wanted]
        )


def _occurrence(series, day):
    start, end = series.moments_on(day)
    event = OnlineEvent(
        series=series,
        occurrence_date=_jalali(day),
        start_at=start,
        end_at=end,
        is_whole_school=series.is_whole_school,
        created_by=series.updated_by or series.created_by,
        updated_by=series.updated_by or series.created_by,
    )
    _copy_details(series, event)
    event.fill_subject()
    return event


def sync_series(series, now=None):
    """Makes ``series``' occurrences match it, then applies closures to them. Returns a ``SyncReport``."""

    now = now or timezone.now()
    with transaction.atomic():
        series = OnlineSeries.objects.select_for_update().get(pk=series.pk)
        report = SyncReport()
        wanted = set(series.dates()) if series.is_active else set()
        existing = {_gregorian(event.occurrence_date): event for event in series.occurrences.all()}
        audience_targets = []

        for day in sorted(wanted | set(existing)):
            start, end = series.moments_on(day)
            event = existing.get(day)
            if event is None:
                if day in wanted and end > now:
                    event = _occurrence(series, day)
                    event.save()
                    report.created += 1
                    audience_targets.append(event)
                continue

            if as_datetime(event.start_at) <= now:
                continue  # started: never changes (D2)
            if event.detached:
                if day not in wanted and event.is_active:
                    report.detached_dropped.append(event)
                continue
            if day not in wanted:
                if event.is_active:
                    before = snapshot(event)
                    event.is_active = False
                    event.save(update_fields=["is_active", "updated_at"])
                    report.deactivated += 1
                    report.changes.append((event, before))
                continue

            before = snapshot(event)
            _copy_details(series, event)
            event.fill_subject()
            event.start_at, event.end_at = start, end
            event.is_active = True
            event.updated_by = series.updated_by or event.updated_by
            if snapshot(event) != before:
                event.save()
                report.updated += 1
                report.changes.append((event, before))
            audience_targets.append(event)

        _copy_targets(series, audience_targets)
        changes.record_many(report.changes, changes.Source.SERIES)
        future = [
            event for event in series.occurrences.select_related("series").filter(is_active=True)
            if as_datetime(event.start_at) > now
        ]
        report += apply_closures(future)
    return report


def has_ended(series, now=None):
    """
    True once the series' last date and every occurrence it made (detached ones
    too) are over. An active postponed occurrence isn't (Phase 3, D7).
    """

    now = now or timezone.now()
    last = max(series.dates(), default=_gregorian(series.end_date))
    if series.moments_on(last)[1] > now:
        return False
    return not series.occurrences.not_ended(now).exists()


def reattach(event, now=None):
    """«برگرداندن به سری»: the occurrence follows its series again and takes the series' current values."""

    if event.series_id is None:
        return SyncReport()
    OnlineEvent.objects.filter(pk=event.pk).update(detached=False)
    return sync_series(event.series, now=now)


# ----------------------------------------------------------------------
# Closures -> occurrences
# ----------------------------------------------------------------------

def _classes_reached(event):
    """The classes ``event``'s audience reaches today, with what ``Closures`` needs (one query)."""

    ids = audience.reached_enrollments(event).order_by().values("school_class_id").distinct()
    return list(SchoolClass.objects.filter(pk__in=ids).only("pk", "year_id", "branch_id", "grade_id"))


def _applies(closure, series):
    if closure.event_type == CalendarEvent.EventType.OFFICIAL_HOLIDAY:
        return True
    return series.cancel_on_unplanned


def evaluate(events):
    """
    ``{event_id: (closure or None, [ClosureNote])}`` for occurrences (read only):
    the closure that cancels each one, if any, and the closures that didn't.
    """

    events = list(events)
    result = {}
    if not events:
        return result
    days = [_gregorian(event.occurrence_date) for event in events]
    by_year = {}
    for event in events:
        by_year.setdefault(event.series.academic_year_id, []).append(event)

    for year_id, year_events in by_year.items():
        loaded = Closures.between(min(days), max(days), academic_year=year_id)
        singles = [(closure, Closures([closure])) for closure in loaded.events(min(days), max(days))]
        for event in year_events:
            day = _gregorian(event.occurrence_date)
            classes = None
            cancelling, notes = None, []
            for closure, single in singles:
                if not (_gregorian(closure.start_date) <= day <= _gregorian(closure.end_date)):
                    continue
                if classes is None:
                    classes = _classes_reached(event)
                covered = sum(1 for school_class in classes if single.is_closed(day, school_class))
                if not covered:
                    continue
                if covered < len(classes):
                    notes.append(ClosureNote(day=day, closure=closure, partial=True))
                elif cancelling is None and _applies(closure, event.series):
                    cancelling = closure
                elif not _applies(closure, event.series):
                    notes.append(ClosureNote(day=day, closure=closure, partial=False))
            result[event.pk] = (cancelling, notes)
    return result


def apply_closures(events):
    """Cancels or restores occurrences by the closure rule. Never touches a status set by hand (D5)."""

    report = SyncReport()
    events = [event for event in events if event.series_id is not None]
    verdicts = evaluate(events)
    for event in events:
        cancelling, notes = verdicts.get(event.pk, (None, []))
        report.notes.extend(notes)
        if event.status_by_hand:
            continue
        before = snapshot(event)
        if cancelling is not None:
            if event.status == OnlineEvent.Status.CANCELLED and event.closure_id == cancelling.pk:
                continue
            event.status = OnlineEvent.Status.CANCELLED
            event.status_note = cancelling.title[:STATUS_NOTE_MAX]
            event.closure = cancelling
            event.save(update_fields=["status", "status_note", "closure", "updated_at"])
            report.cancelled += 1
            report.changes.append((event, before))
        elif event.closure_id is not None:
            event.status = OnlineEvent.Status.SCHEDULED
            event.status_note = ""
            event.closure = None
            event.save(update_fields=["status", "status_note", "closure", "updated_at"])
            report.restored += 1
            report.changes.append((event, before))
    changes.record_many(report.changes, changes.Source.CALENDAR)
    return report


def sync_closures(start, end, academic_year=None, now=None):
    """Applies closures to the future, active occurrences dated ``start``..``end`` (the calendar's signal)."""

    now = now or timezone.now()
    events = OnlineEvent.objects.filter(
        series__isnull=False,
        is_active=True,
        occurrence_date__gte=_jalali(_gregorian(start)),
        occurrence_date__lte=_jalali(_gregorian(end)),
        start_at__gt=to_utc(now),
    ).select_related("series")
    if academic_year is not None:
        events = events.filter(series__academic_year=academic_year)
    with transaction.atomic():
        locked = list(events.select_for_update(of=("self",)).order_by("pk"))
        return apply_closures(locked)


def future_report(series, now=None):
    """What the series page shows (read only): closure notes and detached occurrences whose date dropped out."""

    now = now or timezone.now()
    future = [
        event for event in series.occurrences.select_related("series").filter(is_active=True)
        if as_datetime(event.start_at) > now
    ]
    report = SyncReport()
    for _, notes in evaluate(future).values():
        report.notes.extend(notes)
    wanted = set(series.dates()) if series.is_active else set()
    report.detached_dropped = [
        event for event in future if event.detached and _gregorian(event.occurrence_date) not in wanted
    ]
    report.notes.sort(key=lambda note: (note.day, note.closure.pk))
    return report
