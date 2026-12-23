import jdatetime
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone
from django_jalali.db import models as jmodels

from ..validators import MAX_URL_LENGTH, clean_url, validate_https_url

#: Shown wherever a «کارنامه» link is entered (Phase 3, D2).
SHARED_LINK_WARNING = (
    "این لینک برای همه‌ی مخاطبان یکی است. فایلی که نمره‌ی دانش‌آموزان دیگر در آن است نگذارید."
)

ONE_RESULTS = "هر رویداد فقط یک کارنامه دارد و برای این رویداد ثبت شده است؛ همان را تغییر دهید."


def today_jalali():
    """Today in Tehran, as a ``jDateField`` stores and compares it."""

    return jdatetime.date.fromgregorian(date=timezone.localdate())


class EventLinkQuerySet(models.QuerySet):
    def not_expired(self):
        """A recording's last day is included: it closes at the next Tehran midnight."""

        return self.filter(Q(available_until__isnull=True) | Q(available_until__gte=today_jalali()))


class OnlineEventLink(models.Model):
    """
    What an event leaves behind (Phase 3, D1): recordings, and at most one
    «کارنامه», the same link for the whole audience. A table of its own, so a
    series sync, a copy of the event and the change log never touch one, and
    adding one never detaches an occurrence. Whoever may change the event
    manages them (``permissions.link_rights``), so they have no permissions of
    their own to grant.
    """

    class Kind(models.TextChoices):
        RECORDING = "recording", "ضبط"
        RESULTS = "results", "کارنامه"

    event = models.ForeignKey(
        "online_classes.OnlineEvent", on_delete=models.CASCADE, related_name="links", verbose_name="رویداد"
    )
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.RECORDING, verbose_name="نوع")
    title = models.CharField(max_length=200, verbose_name="عنوان")
    url = models.CharField(
        max_length=MAX_URL_LENGTH, validators=[validate_https_url], verbose_name="لینک",
        help_text="نشانی کامل؛ فقط https.",
    )
    available_until = jmodels.jDateField(
        null=True, blank=True, verbose_name="قابل دیدن تا",
        help_text="فقط برای ضبط؛ خود این روز هم حساب است و خالی یعنی بدون مهلت. پس از آن، لینک در سایت مدرسه بسته "
                  "می‌شود؛ کسی که نشانی اصلی را دارد شاید هنوز بتواند آن را باز کند.",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, editable=False,
        related_name="+", verbose_name="ثبت‌کننده",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, editable=False,
        related_name="+", verbose_name="آخرین ویرایش توسط",
    )
    created_at = jmodels.jDateTimeField(auto_now_add=True, verbose_name="تاریخ ایجاد")
    updated_at = jmodels.jDateTimeField(auto_now=True, verbose_name="آخرین بروزرسانی")

    objects = EventLinkQuerySet.as_manager()

    class Meta:
        verbose_name = "ضبط یا کارنامه"
        verbose_name_plural = "ضبط و کارنامه"
        ordering = ["pk"]
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["event"], condition=Q(kind="results"), name="unique_online_results_per_event",
                violation_error_message=ONE_RESULTS,
            ),
            models.CheckConstraint(
                condition=Q(kind="recording") | Q(available_until__isnull=True), name="online_link_until_is_recording"
            ),
        ]

    def __str__(self):
        return f"{self.get_kind_display()}: {self.title}"

    @property
    def is_results(self):
        return self.kind == self.Kind.RESULTS

    @property
    def is_expired(self):
        return self.available_until is not None and self.available_until < today_jalali()

    def clean_fields(self, exclude=None):
        if "url" not in (exclude or ()):
            self.url = clean_url(self.url)
        super().clean_fields(exclude)

    def clean(self):
        if self.is_results and self.available_until:
            raise ValidationError({"available_until": "«کارنامه» مهلت ندارد؛ این خانه را خالی بگذارید."})
