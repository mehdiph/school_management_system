from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Case, IntegerField, Q, Value, When
from django.utils import timezone
from django_jalali.db import models as jmodels

from core.moments import as_datetime, to_utc, utc_now

from .audience import AudienceTargets
from .details import EventDetails

#: The event's own moments, compared with the clock in queries (``core.moments``).
MOMENT_FIELDS = ("start_at", "end_at")


class Tab(models.TextChoices):
    TODAY = "today", "امروز"
    UPCOMING = "upcoming", "پیش‌رو"
    PAST = "past", "گذشته"


def _end_of_today():
    """The next Tehran midnight, in UTC."""

    today = timezone.localdate()
    midnight = timezone.make_aware(timezone.datetime(today.year, today.month, today.day)) + timedelta(days=1)
    return to_utc(midnight)


def _ended_since(moment):
    return ~Q(status=OnlineEvent.Status.POSTPONED) & Q(end_at__lte=utc_now(), end_at__gt=to_utc(moment))


def _tab_condition(tab):
    """
    One rule for what is on which tab (D9). The clock decides, and nothing
    is stored; a postponed event has no time yet, so it stays in «پیش‌رو»
    until an admin edits it.
    """

    now = utc_now()
    end_of_today = _end_of_today()
    postponed = Q(status=OnlineEvent.Status.POSTPONED)

    if tab == Tab.TODAY:
        return ~postponed & Q(end_at__gt=now, start_at__lt=end_of_today)
    if tab == Tab.UPCOMING:
        return postponed | Q(start_at__gte=end_of_today)
    return _ended_since(now - timedelta(days=settings.ONLINE_PAST_DAYS))


class OnlineEventQuerySet(models.QuerySet):
    def visible(self):
        return self.filter(is_active=True)

    def in_tab(self, tab):
        return self.filter(_tab_condition(tab))

    def with_tab(self):
        """``tab``: the student's tab each event is on now, ``""`` once it is older than «گذشته» (Phase 3, D11)."""

        return self.annotate(
            tab=Case(
                *(When(_tab_condition(tab), then=Value(tab.value)) for tab in Tab),
                default=Value(""),
                output_field=models.CharField(),
            )
        )

    def ended_since(self, moment):
        """Over, and not before ``moment``: the «گذشته» tab and the archive (Phase 3, D5)."""

        return self.filter(_ended_since(moment))

    def current_or_coming(self):
        """Today's and upcoming events, for the dashboard: not ended, or postponed."""

        return self.filter(Q(end_at__gt=utc_now()) | Q(status=OnlineEvent.Status.POSTPONED))

    def for_badge(self, days):
        """The sidebar badge's events (D11): live, starting within ``days`` days, or postponed (no date to go by)."""

        soon = utc_now() + timedelta(days=days)
        return self.current_or_coming().filter(Q(start_at__lte=soon) | Q(status=OnlineEvent.Status.POSTPONED))

    def not_ended(self, now):
        """``has_ended_at`` as a query: those that aren't over at ``now``."""

        return self.filter(Q(end_at__gt=to_utc(now)) | Q(status=OnlineEvent.Status.POSTPONED, is_active=True))

    def in_order(self, tab=Tab.TODAY):
        """Live first, then by start; undated postponed events last, so they can't push real dates out."""

        if tab == Tab.PAST:
            return self.order_by("-end_at", "-pk")

        now = utc_now()
        end_of_today = _end_of_today()
        scheduled = OnlineEvent.Status.SCHEDULED
        return self.annotate(
            order_rank=Case(
                When(status=OnlineEvent.Status.POSTPONED, then=Value(3)),
                When(status=scheduled, start_at__lte=now, end_at__gt=now, then=Value(0)),
                When(start_at__lt=end_of_today, then=Value(1)),
                default=Value(2),
                output_field=IntegerField(),
            )
        ).order_by("order_rank", "start_at", "pk")


class OnlineEvent(EventDetails, AudienceTargets):
    """
    A live class, exam or meeting on an external platform, or an in-school one
    announced here. An occurrence of an ``OnlineSeries`` is an ordinary event
    with ``series`` and ``occurrence_date`` set (D1): everything that reads
    events works on it unchanged.
    """

    class Status(models.TextChoices):
        SCHEDULED = "scheduled", "طبق برنامه"
        CANCELLED = "cancelled", "لغو شده"
        POSTPONED = "postponed", "به تعویق افتاده"

    class State(models.TextChoices):
        """Derived from the clock, never stored."""

        UPCOMING = "upcoming", "پیش‌رو"
        LIVE = "live", "در حال برگزاری"
        ENDED = "ended", "پایان یافته"

    platform = models.ForeignKey(
        "online_classes.OnlinePlatform",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="events",
        verbose_name="پلتفرم",
    )
    start_at = jmodels.jDateTimeField(verbose_name="شروع")
    end_at = jmodels.jDateTimeField(verbose_name="پایان")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.SCHEDULED, verbose_name="وضعیت")
    status_note = models.CharField(
        max_length=300,
        blank=True,
        verbose_name="توضیح وضعیت",
        help_text="برای «لغو شده» و «به تعویق افتاده» لازم است و به خانواده‌ها نشان داده می‌شود.",
    )
    is_active = models.BooleanField(
        default=True, verbose_name="فعال", help_text="غیرفعال یعنی کاملاً پنهان؛ برای اعلام لغو، «وضعیت» را تغییر دهید."
    )

    # -- an occurrence of a series (D1, D2, D5)
    series = models.ForeignKey(
        "online_classes.OnlineSeries",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        editable=False,
        related_name="occurrences",
        verbose_name="سری",
    )
    occurrence_date = jmodels.jDateField(null=True, blank=True, editable=False, verbose_name="تاریخ جلسه‌ی سری")
    detached = models.BooleanField(
        default=False,
        editable=False,
        verbose_name="جدا از سری",
        help_text="این جلسه جداگانه ویرایش شده است؛ ویرایش سری آن را تغییر نمی‌دهد.",
    )
    status_by_hand = models.BooleanField(
        default=False,
        editable=False,
        verbose_name="وضعیت با دست تعیین شده",
        help_text="تقویم مدرسه دیگر وضعیت این جلسه را تغییر نمی‌دهد.",
    )
    closure = models.ForeignKey(
        "academic_calendar.CalendarEvent",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        editable=False,
        related_name="+",
        verbose_name="لغو به‌خاطر تعطیلی",
    )

    created_at = jmodels.jDateTimeField(auto_now_add=True, verbose_name="تاریخ ایجاد")
    updated_at = jmodels.jDateTimeField(auto_now=True, verbose_name="آخرین بروزرسانی")

    objects = OnlineEventQuerySet.as_manager()

    class Meta:
        verbose_name = "کلاس یا آزمون آنلاین"
        verbose_name_plural = "کلاس‌ها و آزمون‌های آنلاین"
        ordering = ["-start_at", "-pk"]
        constraints = [
            models.CheckConstraint(condition=Q(end_at__gt=models.F("start_at")), name="online_event_end_after_start"),
            models.UniqueConstraint(
                fields=["series", "occurrence_date"],
                condition=Q(series__isnull=False),
                name="unique_online_occurrence_per_series_date",
            ),
        ]
        indexes = [
            models.Index(fields=["is_active", "start_at", "end_at"], name="online_event_window_idx"),
        ]

    def __str__(self):
        return self.title

    # ---------------------------------------------------------------- moments

    @property
    def start(self):
        return as_datetime(self.start_at)

    @property
    def end(self):
        return as_datetime(self.end_at)

    @property
    def is_scheduled(self):
        return self.status == self.Status.SCHEDULED

    @property
    def is_postponed(self):
        return self.status == self.Status.POSTPONED

    @property
    def is_cancelled(self):
        return self.status == self.Status.CANCELLED

    @property
    def join_opens_at(self):
        lead = self.join_lead_minutes
        if lead is None:
            lead = settings.ONLINE_JOIN_LEAD_MINUTES
        return self.start - timedelta(minutes=lead)

    @property
    def credentials_open_at(self):
        """Never later than the join button, which needs them (D11)."""

        return min(self.join_opens_at, self.start - timedelta(hours=self.credentials_lead_hours))

    def state_at(self, now):
        if now < self.start:
            return self.State.UPCOMING
        if now < self.end:
            return self.State.LIVE
        return self.State.ENDED

    def has_ended_at(self, now):
        """
        Really over, for anything that clears personal data (Phase 3, D7). An
        active postponed event keeps its old time until the new one is entered,
        so it isn't; a cancelled or inactive one is, once its time has passed.
        """

        return self.state_at(now) == self.State.ENDED and not (self.is_postponed and self.is_active)

    def takes_links_at(self, now):
        """Recordings and «کارنامه» belong to a session that was held (Phase 3, D1); students see them only then too."""

        return self.is_scheduled and self.state_at(now) == self.State.ENDED

    def can_join_at(self, now):
        return self.is_scheduled and self.join_opens_at <= now < self.end

    def credentials_open_on(self, now):
        return (
            self.is_scheduled
            and self.access_mode == self.AccessMode.PERSONAL
            and self.credentials_open_at <= now < self.end
        )

    def next_change_after(self, now):
        """The next moment this event's card looks different, or ``None``."""

        if not self.is_scheduled:
            return None
        moments = [self.credentials_open_at, self.join_opens_at, self.start, self.end]
        return min((moment for moment in moments if moment > now), default=None)

    # ------------------------------------------------------------------- rules

    def clean(self):
        errors = self.details_errors()

        if self.start_at and self.end_at and self.end <= self.start:
            errors["end_at"] = "پایان باید بعد از شروع باشد."

        if not self.is_scheduled and not self.status_note.strip():
            errors["status_note"] = "برای لغو یا تعویق، یک توضیح کوتاه برای خانواده‌ها بنویسید."

        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        for name in MOMENT_FIELDS:
            setattr(self, name, to_utc(getattr(self, name)))
        self.fill_subject()
        super().save(*args, **kwargs)

