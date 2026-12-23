"""Writes and rules of online classes; admin pages and the importer call these."""

from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from . import audience, changes
from .models import AnnouncementAck, AnnouncementDismissal, OnlineEvent, OnlineEventAccess, OnlineEventLink, OnlineEventOpen
from .models.access import CLEARED_FIELDS
from .models.link import ONE_RESULTS

COPY_SUFFIX = " (کپی)"


def save_item(item, user):
    """Saves an event, series, announcement or link with who made it and who changed it last."""

    if item._state.adding:
        item.created_by = user
    item.updated_by = user
    item.save()


def save_event(event, user):
    """``save_item``, with the change log of an existing event (D9). Returns the kinds that changed."""

    before = None if event._state.adding else changes.snapshot(OnlineEvent.objects.get(pk=event.pk))
    save_item(event, user)
    return changes.record(event, before, user=user) if before is not None else []


@transaction.atomic
def duplicate_event(event, user=None):
    """
    A hidden copy with the same audience, without personal access rows. It
    starts inactive (D24): visible at once, it would appear with the old time.
    A copy of a series' occurrence is a standalone event: the series already
    has its occurrence on that date, and a sync must not touch the copy.
    """

    max_title = OnlineEvent._meta.get_field("title").max_length - len(COPY_SUFFIX)

    # A fresh instance: one from the admin's list carries prefetched targets,
    # and ``set()`` on those would see the original's rows and add nothing.
    copy = OnlineEvent.objects.get(pk=event.pk)
    copy.pk = None
    copy._state.adding = True
    copy.title = event.title[:max_title] + COPY_SUFFIX
    copy.status = OnlineEvent.Status.SCHEDULED
    copy.status_note = ""
    copy.is_active = False
    copy.series = None
    copy.occurrence_date = None
    copy.detached = False
    copy.status_by_hand = False
    copy.closure = None
    copy.created_by = user
    copy.updated_by = user
    copy.save()

    for field in audience.ALL_TARGET_FIELDS:
        getattr(copy, field).set(getattr(event, field).all())
    return copy


@transaction.atomic
def save_link(link, user):
    """
    Adds or changes a recording or «کارنامه» (Phase 3, D1). ``ValidationError``
    when the event takes none, or already has its one «کارنامه»: both are
    checked again here with the event locked, so two saves can't race.
    """

    event = OnlineEvent.objects.select_for_update().get(pk=link.event_id)
    if not event.takes_links_at(timezone.now()):
        raise ValidationError("ضبط و کارنامه فقط برای رویدادی است که برگزار شده و تمام شده باشد.")
    if link.is_results and has_results(event.pk, keep=link.pk):
        raise ValidationError(ONE_RESULTS)
    save_item(link, user)


def has_results(event_id, keep=None):
    """The event already has a «کارنامه» other than the row ``keep``."""

    results = OnlineEventLink.objects.filter(event=event_id, kind=OnlineEventLink.Kind.RESULTS)
    return results.exclude(pk=keep).exists()


def exclude_student(item, student_id):
    """«نشان نده» (Phase 2, D24): a student of the item's audience no longer receives it. False: not in the audience."""

    if not audience.reached_enrollments(item).filter(student=student_id).exists():
        return False
    item.excluded_students.add(student_id)
    return True


def restore_student(item, student_id):
    """«برگرداندن» (D24): only an excluded student of the item's own classes. False: anyone else, and nothing changes."""

    if not audience.excluded_in_classes(item).filter(student=student_id).exists():
        return False
    item.excluded_students.remove(student_id)
    return True


def record_open(event, student_profile):
    """One more open of the event's link by the student (D13): one row per pair, counted with ``F()``."""

    now = timezone.now()
    row, created = OnlineEventOpen.objects.get_or_create(
        event=event, student=student_profile, defaults={"first_opened_at": now, "last_opened_at": now}
    )
    if not created:
        OnlineEventOpen.objects.filter(pk=row.pk).update(count=F("count") + 1, last_opened_at=now)
    return row


def mark_seen(cards, student_id):
    """The student has now seen the new or changed cards of a page (D10): one upsert, or nothing."""

    return changes.mark_seen([card.event for card in cards if card.is_marked], student_id)


def acknowledge(announcement, student_profile):
    """
    «متوجه شدم» (D15): idempotent. A banner that may be closed is closed too,
    so a parent taps once; an urgent one stays, showing «تأیید شد».
    """

    AnnouncementAck.objects.get_or_create(
        announcement=announcement, student=student_profile, defaults={"acknowledged_at": timezone.now()}
    )
    if announcement.can_be_dismissed:
        dismiss(announcement, student_profile)
        return True
    return False


def dismiss(announcement, student_profile):
    """Idempotent: a repeated click changes nothing."""

    AnnouncementDismissal.objects.get_or_create(announcement=announcement, student=student_profile)


def missing_access(event):
    """The current enrolments of a personal-mode event's audience with no access row."""

    have = OnlineEventAccess.objects.applying_to(event).live().values_list("student_id", flat=True)
    return audience.reached_enrollments(event).exclude(student__in=have)


def clear_access_rows(events):
    """Deletes the personal rows of events that have ended (D19; Phase 3, D7). Returns how many rows went."""

    now = timezone.now()
    ended = [event.pk for event in events if event.has_ended_at(now)]
    deleted, _ = OnlineEventAccess.objects.filter(event__in=ended).delete()
    return deleted


def clear_series_access_rows(series_list):
    """Deletes the rows of series whose last occurrence has ended (D3); occurrences' own rows are left. Returns how many went."""

    from .series import has_ended

    ended = [item.pk for item in series_list if has_ended(item)]
    deleted, _ = OnlineEventAccess.objects.filter(series__in=ended).delete()
    return deleted


def retention_cutoff(now=None):
    """What ended at this moment or earlier has kept its personal data long enough (Phase 3, D8)."""

    days = settings.ONLINE_ACCESS_RETENTION_DAYS
    if days < 0:
        raise ImproperlyConfigured("ONLINE_ACCESS_RETENTION_DAYS can't be negative.")
    return (now or timezone.now()) - timedelta(days=days)


@transaction.atomic
def clear_access(owner, cutoff):
    """
    Empties the personal rows ``owner`` (an event or a series) holds itself, if
    it had ended by ``cutoff`` (Phase 3, D9): links, usernames, passwords,
    codes and notes go, the rows stay with ``cleared_at``. Asked again here
    with the owner locked, since it may have been given a new time meanwhile.
    Nobody edited anything, so ``updated_*`` and the change log stay as they
    are. Returns how many rows were emptied; a second call empties none.
    """

    from .series import has_ended

    owner = type(owner).objects.select_for_update().get(pk=owner.pk)
    if isinstance(owner, OnlineEvent):
        over = owner.has_ended_at(cutoff)
    else:
        list(owner.occurrences.select_for_update().order_by("pk").values_list("pk", flat=True))
        over = has_ended(owner, cutoff)
    if not over:
        return 0
    return OnlineEventAccess.objects.of(owner).live().update(
        cleared_at=timezone.now(), **{name: "" for name in CLEARED_FIELDS}
    )


@transaction.atomic
def save_access_import(plan, user=None):
    """
    Creates or updates every row of a valid import plan, all or nothing, with
    the event locked so two imports can't interleave. A blank cell keeps what
    is stored: a file of corrected passwords can't wipe links (D18).
    """

    owner = plan.event  # an event or a series (Phase 2, D3)
    type(owner).objects.select_for_update().get(pk=owner.pk)
    existing = {
        row.student_id: row
        for row in OnlineEventAccess.objects.select_for_update().of(owner)
    }

    created = updated = 0
    noticed = []
    for item in plan.rows_to_save:
        row = existing.get(item.student.pk)
        if row is None:
            row = OnlineEventAccess(student=item.student)
            row.set_owner(owner)
            created += 1
        elif row.is_cleared:
            created += 1  # it counted as no row (Phase 3, D9)
        else:
            updated += 1
        way_in = row.pk is None or bool(item.url or item.password or item.access_code) or (
            bool(item.username) and item.username != row.username
        )
        row.set_secrets(url=item.url, password=item.password, access_code=item.access_code)
        row.username = item.username or row.username
        row.note = item.note or row.note
        row.updated_by = user
        row.save()
        if way_in:
            noticed.append(row)  # D9; a note alone is not a change
    changes.record_access_many(noticed, user=user)
    return created, updated
