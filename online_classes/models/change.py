from django.conf import settings
from django.db import models
from django.utils import timezone


class OnlineEventChange(models.Model):
    """
    One change a student should notice (Phase 2, D9): the time, the link, the
    status, or one student's personal row. Links and secrets are never stored
    here, only ``••••••``. ``student`` is set for a personal-row change (that
    student only) and empty for a change everyone sees.
    """

    class Kind(models.TextChoices):
        TIME = "time", "زمان"
        LINK = "link", "لینک"
        STATUS = "status", "وضعیت"
        ACCESS = "access", "اطلاعات ورود"

    class Source(models.TextChoices):
        ADMIN = "admin", "مدیر"
        SERIES = "series", "سری"
        CALENDAR = "calendar", "تقویم"

    event = models.ForeignKey(
        "online_classes.OnlineEvent", on_delete=models.CASCADE, related_name="changes", verbose_name="رویداد"
    )
    kind = models.CharField(max_length=10, choices=Kind.choices, verbose_name="نوع تغییر")
    student = models.ForeignKey(
        "student.StudentProfile", on_delete=models.CASCADE, null=True, blank=True, related_name="+",
        verbose_name="دانش‌آموز",
    )
    source = models.CharField(max_length=10, choices=Source.choices, default=Source.ADMIN, verbose_name="منشأ")
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
        verbose_name="تغییر توسط",
    )
    changed_at = models.DateTimeField(default=timezone.now, verbose_name="زمان تغییر")
    old_value = models.CharField(max_length=300, blank=True, verbose_name="مقدار قبلی")
    new_value = models.CharField(max_length=300, blank=True, verbose_name="مقدار تازه")

    class Meta:
        verbose_name = "تغییر رویداد"
        verbose_name_plural = "تغییرهای رویداد"
        ordering = ["-changed_at", "-pk"]
        indexes = [models.Index(fields=["event", "changed_at"], name="online_change_event_idx")]

    def __str__(self):
        return f"{self.get_kind_display()} · {self.event_id}"


class OnlineEventSeen(models.Model):
    """When a student last saw an event's card on «کلاس‌های آنلاین» (D10): one row per pair."""

    event = models.ForeignKey("online_classes.OnlineEvent", on_delete=models.CASCADE, related_name="+")
    student = models.ForeignKey("student.StudentProfile", on_delete=models.CASCADE, related_name="+")
    last_seen_at = models.DateTimeField()

    class Meta:
        verbose_name = "دیده‌شدن رویداد"
        verbose_name_plural = "دیده‌شدن رویدادها"
        constraints = [
            models.UniqueConstraint(fields=["event", "student"], name="unique_online_seen_per_student"),
        ]
