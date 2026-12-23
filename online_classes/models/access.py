from django.conf import settings
from django.db import models
from django.db.models import Q
from django_jalali.db import models as jmodels

from .. import crypto

#: Stored encrypted (D14). Read through ``secret``, never loaded into a page by accident.
SECRET_FIELDS = ("url_encrypted", "password_encrypted", "access_code_encrypted")
#: A row needs one of these to be of any use to a student.
WAY_IN_FIELDS = (*SECRET_FIELDS, "username")
#: What the retention command empties (Phase 3, D10): the note too, since staff write passwords in it.
CLEARED_FIELDS = (*WAY_IN_FIELDS, "note")


def owner_field(owner):
    """The column of an access row that points at ``owner``: ``"series"`` for a weekly series, else ``"event"``."""

    return "series" if owner._meta.model_name == "onlineseries" else "event"


class AccessQuerySet(models.QuerySet):
    def of(self, owner):
        """The rows ``owner`` (an event or a series) holds itself."""

        return self.filter(**{owner_field(owner): owner})

    def live(self):
        """Without the cleared rows, which give nobody a way in (Phase 3, D9)."""

        return self.filter(cleared_at__isnull=True)

    def applying_to(self, owner):
        """
        The rows that can give a student a way into ``owner``: an event's own
        rows, plus its series' rows for an occurrence (Phase 2, D3); a series'
        own rows. Order with ``own_first`` to get, per student, the one that wins.
        """

        if owner_field(owner) == "event" and owner.series_id:
            return self.filter(Q(event=owner) | Q(series_id=owner.series_id))
        return self.of(owner)

    def own_first(self):
        """An occurrence's own row before its series' row: the whole row wins, never field by field (D3)."""

        return self.order_by(models.F("event_id").asc(nulls_last=True), "pk")


class OnlineEventAccess(models.Model):
    """
    One student's way into a personal-mode event: a link and/or a username,
    password or access code. The link, password and code are encrypted at rest
    in explicit ``*_encrypted`` columns: they appear in the admin history, logs
    and ``dumpdata`` only as tokens, and reading one is a deliberate call.

    A row belongs to exactly one owner: an event, or a weekly series (Phase 2,
    D3), whose row serves every occurrence where the student has no row of
    their own.

    Some time after the owner has ended, ``clear_online_access`` empties the
    row and sets ``cleared_at`` (Phase 3, D9). A cleared row only proves that
    the student had a way in; everywhere else it counts as no row, and saving
    a new way in makes it an ordinary row again.
    """

    event = models.ForeignKey(
        "online_classes.OnlineEvent", on_delete=models.CASCADE, null=True, blank=True,
        related_name="access_rows", verbose_name="رویداد",
    )
    series = models.ForeignKey(
        "online_classes.OnlineSeries", on_delete=models.CASCADE, null=True, blank=True,
        related_name="access_rows", verbose_name="سری",
    )
    student = models.ForeignKey(
        "student.StudentProfile", on_delete=models.CASCADE, related_name="+", verbose_name="دانش‌آموز"
    )
    url_encrypted = models.TextField(blank=True, editable=False)
    username = models.CharField(max_length=150, blank=True, verbose_name="نام کاربری")
    password_encrypted = models.TextField(blank=True, editable=False)
    access_code_encrypted = models.TextField(blank=True, editable=False)
    note = models.CharField(max_length=300, blank=True, verbose_name="توضیح")
    cleared_at = models.DateTimeField(null=True, blank=True, editable=False, verbose_name="پاک‌شدن اطلاعات")
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, editable=False,
        related_name="+", verbose_name="آخرین ویرایش توسط",
    )
    created_at = jmodels.jDateTimeField(auto_now_add=True, verbose_name="تاریخ ایجاد")
    updated_at = jmodels.jDateTimeField(auto_now=True, verbose_name="آخرین بروزرسانی")

    objects = AccessQuerySet.as_manager()

    class Meta:
        verbose_name = "دسترسی شخصی"
        verbose_name_plural = "دسترسی‌های شخصی"
        ordering = ["student__user__last_name", "student__user__first_name", "pk"]
        permissions = [
            ("view_access_secret", "می‌تواند رمز، کد و لینک شخصی دانش‌آموزان را ببیند"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(event__isnull=False, series__isnull=True) | Q(event__isnull=True, series__isnull=False),
                name="online_access_has_one_owner",
            ),
            models.UniqueConstraint(
                fields=["event", "student"], condition=Q(event__isnull=False), name="unique_online_access_per_student"
            ),
            models.UniqueConstraint(
                fields=["series", "student"], condition=Q(series__isnull=False),
                name="unique_online_series_access_per_student",
            ),
            models.CheckConstraint(
                condition=(
                    Q(cleared_at__isnull=True)
                    & ~Q(url_encrypted="", username="", password_encrypted="", access_code_encrypted="")
                ) | (
                    Q(cleared_at__isnull=False)
                    & Q(url_encrypted="", username="", password_encrypted="", access_code_encrypted="", note="")
                ),
                name="online_access_has_a_way_in",
            ),
        ]

    def __str__(self):
        return f"دسترسی شخصی #{self.pk}"

    def save(self, *args, **kwargs):
        if self.cleared_at is not None and any(getattr(self, name) for name in WAY_IN_FIELDS):
            self.cleared_at = None  # filled again
        super().save(*args, **kwargs)

    @property
    def is_cleared(self):
        return self.cleared_at is not None

    @property
    def owner(self):
        return self.series if self.series_id else self.event

    @property
    def owner_id(self):
        return self.series_id or self.event_id

    @property
    def owner_kind(self):
        return "series" if self.series_id else "event"

    def set_owner(self, owner):
        setattr(self, owner_field(owner), owner)

    def set_secrets(self, *, url=None, password=None, access_code=None):
        """``None`` keeps a value; a blank one never overwrites it (D15, D18)."""

        if url:
            self.url_encrypted = crypto.encrypt(url)
        if password:
            self.password_encrypted = crypto.encrypt(password)
        if access_code:
            self.access_code_encrypted = crypto.encrypt(access_code)

    def read_secrets(self):
        """``{"url", "password", "access_code"}`` in plain text, or ``crypto.DecryptionFailed``."""

        return {
            "url": crypto.decrypt(self.url_encrypted),
            "password": crypto.decrypt(self.password_encrypted),
            "access_code": crypto.decrypt(self.access_code_encrypted),
        }
