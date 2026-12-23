"""
What changed on an event, for the students who should notice (Phase 2, §3).

* ``snapshot(event)`` / ``record(event, before, ...)``: every write path that
  can change an event's time, link or status takes a snapshot first and calls
  ``record`` after saving; it writes one ``OnlineEventChange`` per kind that
  changed (D9). Links are never stored, only ``MASK``.
* ``record_access(row, ...)``: a personal row's link, username, password or
  code changed; for that student only. A series row is recorded on every
  future, active, non-detached occurrence where the student has no row of
  their own (D3).
* ``marks(queryset, student_id)``: the «جدید» / «تغییر کرد» flags as
  annotations of the events query, so the cards cost no extra query (D10);
  ``mark_seen`` writes what the student has now seen, in one query.
* ``urgent_banner(event, kinds, user)``: the urgent announcement offered on
  the event form (D12).

The settings ``ONLINE_NEW_DAYS``, ``ONLINE_BADGE_DAYS`` and
``ONLINE_URGENT_CHANGE_HOURS`` are read only here.
"""

from datetime import datetime, timedelta
from datetime import timezone as dt_timezone

from django.conf import settings
from django.db.models import Exists, OuterRef, Q, Subquery, Value
from django.db.models.functions import Coalesce
from django.utils import timezone

from core.moments import as_datetime, to_utc
from core.templatetags.jalali_tags import fa_digits, format_jalali

from . import audience
from .models import Announcement, OnlineEvent, OnlineEventAccess, OnlineEventChange, OnlineEventSeen

Kind = OnlineEventChange.Kind
Source = OnlineEventChange.Source
MASK = "••••••"
#: The kinds the urgent banner offer reacts to (D12); a personal row is never one.
URGENT_KINDS = (Kind.TIME, Kind.LINK, Kind.STATUS)
#: Older than anything stored: "never seen" compares with this.
_NEVER = datetime(2000, 1, 1, tzinfo=dt_timezone.utc)


def new_days():
    return settings.ONLINE_NEW_DAYS


def badge_days():
    return settings.ONLINE_BADGE_DAYS


def urgent_hours():
    return settings.ONLINE_URGENT_CHANGE_HOURS


# ----------------------------------------------------------------------
# Recording
# ----------------------------------------------------------------------

def snapshot(event):
    """The values ``record`` compares; take it before the write."""

    return {
        "start_at": to_utc(event.start_at),
        "end_at": to_utc(event.end_at),
        "join_url": event.join_url,
        "platform_id": event.platform_id,
        "status": event.status,
        "status_note": event.status_note,
    }


def _time_text(values):
    start, end = timezone.localtime(values["start_at"]), timezone.localtime(values["end_at"])
    return fa_digits(f"{format_jalali(start.date())} {start:%H:%M} تا {end:%H:%M}")


def _status_text(values):
    label = OnlineEvent.Status(values["status"]).label
    return f"{label}: {values['status_note']}" if values["status_note"] else label


def diff(before, after):
    """``[(kind, old, new)]`` between two snapshots."""

    found = []
    if (before["start_at"], before["end_at"]) != (after["start_at"], after["end_at"]):
        found.append((Kind.TIME, _time_text(before), _time_text(after)))
    if (before["join_url"], before["platform_id"]) != (after["join_url"], after["platform_id"]):
        found.append((Kind.LINK, MASK, MASK))
    if before["status"] != after["status"]:
        found.append((Kind.STATUS, _status_text(before), _status_text(after)))
    return found


def record(event, before, user=None, source=Source.ADMIN):
    """Writes what changed since ``before`` (a ``snapshot``); returns the kinds."""

    found = diff(before, snapshot(event))
    OnlineEventChange.objects.bulk_create([
        OnlineEventChange(
            event=event, kind=kind, changed_by=user, source=source,
            old_value=old[:300], new_value=new[:300],
        )
        for kind, old, new in found
    ])
    return [kind for kind, _, _ in found]


def record_many(pairs, source):
    """``[(event, before)]`` from a sync: recorded with no user (D9)."""

    for event, before in pairs:
        record(event, before, user=None, source=source)


def record_access(row, user=None):
    """A personal row's way in changed: one «اطلاعات ورود» change per event it serves (D3, D9)."""

    return record_access_many([row], user=user)


def record_access_many(rows, user=None):
    """
    ``record_access`` for many rows (an import) in at most three queries: a
    series row is recorded on its future, active, non-detached occurrences
    where the student has no row of their own.
    """

    rows = list(rows)
    pairs = [(row.event_id, row.student_id) for row in rows if row.event_id]
    by_series = {}
    for row in rows:
        if row.series_id:
            by_series.setdefault(row.series_id, set()).add(row.student_id)
    if by_series:
        occurrences = list(
            OnlineEvent.objects.filter(
                series_id__in=by_series, is_active=True, detached=False, start_at__gt=to_utc(timezone.now())
            ).values_list("pk", "series_id")
        )
        students = set().union(*by_series.values())
        own = set(
            OnlineEventAccess.objects.live().filter(event__in=[pk for pk, _ in occurrences], student_id__in=students)
            .values_list("event_id", "student_id")
        )
        pairs += [
            (event_id, student_id)
            for event_id, series_id in occurrences
            for student_id in sorted(by_series[series_id])
            if (event_id, student_id) not in own
        ]
    OnlineEventChange.objects.bulk_create([
        OnlineEventChange(
            event_id=event_id, kind=Kind.ACCESS, student_id=student_id, changed_by=user,
            old_value=MASK, new_value=MASK,
        )
        for event_id, student_id in pairs
    ])
    return len(pairs)


def recent(event, limit=10):
    """The event page's latest changes: one query."""

    return list(event.changes.select_related("changed_by", "student__user")[:limit])


# ----------------------------------------------------------------------
# «جدید» and «تغییر کرد» (D10)
# ----------------------------------------------------------------------

def marks(events, student_id):
    """
    ``events`` annotated with ``seen_at`` (or ``None``) and ``changed_<kind>``
    booleans: changes recorded since the student last saw the event, for
    everyone or for this student. Still one query.
    """

    seen = OnlineEventSeen.objects.filter(event=OuterRef("pk"), student_id=student_id).values("last_seen_at")[:1]
    events = events.annotate(seen_at=Subquery(seen))
    events = events.annotate(seen_since=Coalesce("seen_at", Value(_NEVER)))
    flags = {}
    for kind in Kind:
        flags[f"changed_{kind.value}"] = Exists(
            OnlineEventChange.objects.filter(
                Q(student__isnull=True) | Q(student_id=student_id),
                event=OuterRef("pk"), kind=kind, changed_at__gt=OuterRef("seen_since"),
            )
        )
    return events.annotate(**flags)


def is_new(event, now=None):
    """Never seen, and created within ``ONLINE_NEW_DAYS``."""

    if getattr(event, "seen_at", "missing") is not None:
        return False
    now = now or timezone.now()
    return as_datetime(event.created_at) >= now - timedelta(days=new_days())


def changed_kinds(event):
    """The labels of what changed since the student last saw ``event``, in a fixed order."""

    return [kind.label for kind in Kind if getattr(event, f"changed_{kind.value}", False)]


def mark_seen(events, student_id, now=None):
    """
    The student has now seen ``events`` (those whose card was new or changed):
    one upsert, and no query at all when there is nothing to write.
    """

    events = list(events)
    if not events:
        return 0
    now = now or timezone.now()
    OnlineEventSeen.objects.bulk_create(
        [OnlineEventSeen(event=event, student_id=student_id, last_seen_at=now) for event in events],
        update_conflicts=True,
        unique_fields=["event", "student"],
        update_fields=["last_seen_at"],
    )
    return len(events)


# ----------------------------------------------------------------------
# The urgent banner offer (D12)
# ----------------------------------------------------------------------

_BANNER_TEXT = {
    Kind.TIME: "زمان این {kind} تغییر کرد.",
    Kind.LINK: "لینک ورود این {kind} تغییر کرد؛ لینک تازه را از صفحه‌ی «کلاس‌های آنلاین» بگیرید.",
    Kind.STATUS: "وضعیت این {kind}: {status}.",
}


def urgent_refusal(event, kinds, now=None):
    """Why the offer can't be acted on, or ``""`` when it can: not ended, and starting within the setting's hours."""

    if not set(kinds) & set(URGENT_KINDS):
        return "اطلاعیه‌ی فوری ساخته نشد: زمان، لینک یا وضعیت این رویداد تغییر نکرده است."
    now = now or timezone.now()
    if as_datetime(event.end_at) <= now:
        return "اطلاعیه‌ی فوری ساخته نشد: این رویداد تمام شده است."
    if as_datetime(event.start_at) > now + timedelta(hours=urgent_hours()):
        return f"اطلاعیه‌ی فوری ساخته نشد: این رویداد در {fa_digits(urgent_hours())} ساعت آینده شروع نمی‌شود."
    return ""


def urgent_banner(event, kinds, user=None, now=None):
    """An urgent announcement for the event's audience, shown until its end. Never a link or a secret."""

    now = now or timezone.now()
    noun = event.kind_noun
    lines = [
        _BANNER_TEXT[kind].format(kind=noun, status=event.get_status_display())
        for kind in URGENT_KINDS if kind in kinds
    ]
    banner = Announcement.objects.create(
        title=f"تغییر در «{event.title}»"[:120],
        body=" ".join(lines)[:600],
        level=Announcement.Level.URGENT,
        event=event,
        visible_from=to_utc(now),
        visible_until=to_utc(max(as_datetime(event.end_at), now + timedelta(minutes=1))),
        is_whole_school=event.is_whole_school,
        created_by=user,
        updated_by=user,
    )
    for name in audience.ALL_TARGET_FIELDS:
        getattr(banner, name).set(getattr(event, name).all())
    return banner
