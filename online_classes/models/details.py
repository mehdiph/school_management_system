from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator
from django.db import models

from ..validators import MAX_URL_LENGTH, clean_url, validate_https_url


class EventDetails(models.Model):
    """
    What an event is and how families get in: shared by ``OnlineEvent`` and
    ``OnlineSeries`` (Phase 2, D2), so a series copies exactly these fields to
    its occurrences and both are checked by the same rules. ``platform`` is
    declared by each model, so the event's ``related_name`` stays as it was.
    """

    class EventType(models.TextChoices):
        CLASS = "class", "کلاس"
        EXAM = "exam", "آزمون"
        MEETING = "meeting", "جلسه"
        OTHER = "other", "سایر"

    class AccessMode(models.TextChoices):
        SHARED = "shared", "لینک مشترک برای همه"
        PERSONAL = "personal", "اطلاعات ورود جدا برای هر دانش‌آموز"
        INFO = "info", "فقط اطلاع‌رسانی (بدون لینک)"

    title = models.CharField(max_length=200, verbose_name="عنوان")
    event_type = models.CharField(
        max_length=10, choices=EventType.choices, default=EventType.CLASS, verbose_name="نوع"
    )
    subject = models.ForeignKey(
        "school.Subject", on_delete=models.PROTECT, null=True, blank=True, related_name="+", verbose_name="درس"
    )
    class_subject = models.ForeignKey(
        "school.ClassSubject", on_delete=models.PROTECT, null=True, blank=True, related_name="+", verbose_name="درس کلاس"
    )
    description = models.TextField(blank=True, verbose_name="توضیحات")
    access_mode = models.CharField(
        max_length=10, choices=AccessMode.choices, default=AccessMode.SHARED, verbose_name="نحوه‌ی دسترسی"
    )
    join_url = models.CharField(
        max_length=MAX_URL_LENGTH,
        blank=True,
        validators=[validate_https_url],
        verbose_name="لینک ورود",
        help_text="https. برای «لینک مشترک» لازم است؛ در حالت «جدا برای هر دانش‌آموز» برای کسانی به کار می‌رود "
                  "که لینک خودشان را ندارند.",
    )
    join_lead_minutes = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MaxValueValidator(1440)],
        verbose_name="باز شدن دکمه‌ی ورود (چند دقیقه قبل از شروع)",
        help_text="خالی یعنی مقدار پیش‌فرض مدرسه.",
    )
    credentials_lead_hours = models.PositiveSmallIntegerField(
        default=0,
        validators=[MaxValueValidator(168)],
        verbose_name="نمایش اطلاعات ورود از چند ساعت قبل از شروع",
        help_text="فقط برای «جدا برای هر دانش‌آموز»، تا خانواده‌ها ورود را پیش از آزمون امتحان کنند. "
                  "۰ یعنی همزمان با باز شدن دکمه‌ی ورود. دکمه‌ی ورود زودتر باز نمی‌شود.",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, editable=False,
        related_name="+", verbose_name="ثبت‌کننده",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, editable=False,
        related_name="+", verbose_name="آخرین ویرایش توسط",
    )

    #: The fields a series copies to its occurrences (D2), beside the times and the audience.
    DETAIL_FIELDS = (
        "title", "event_type", "platform", "subject", "class_subject", "description", "access_mode", "join_url",
        "join_lead_minutes", "credentials_lead_hours",
    )

    class Meta:
        abstract = True

    @property
    def kind_noun(self):
        """«کلاس», «آزمون» or «جلسه» for the student's messages; «برنامه» for anything else."""

        if self.event_type == self.EventType.OTHER:
            return "برنامه"
        return self.EventType(self.event_type).label

    @property
    def is_personal(self):
        return self.access_mode == self.AccessMode.PERSONAL

    def clean_fields(self, exclude=None):
        # Store the link without the invisible marks a copy from a messenger brings along.
        if "join_url" not in (exclude or ()):
            self.join_url = clean_url(self.join_url)
        super().clean_fields(exclude)

    def details_errors(self):
        """``{field: message}`` for the access mode, platform, link, leads and subject rules."""

        errors = {}
        if self.access_mode == self.AccessMode.INFO:
            if self.join_url:
                errors["join_url"] = "رویداد «فقط اطلاع‌رسانی» لینک ندارد."
        elif self.platform_id is None:
            errors["platform"] = "پلتفرم را انتخاب کنید؛ فقط رویداد «فقط اطلاع‌رسانی» می‌تواند بدون پلتفرم باشد."

        if self.access_mode == self.AccessMode.SHARED and not self.join_url:
            errors["join_url"] = "برای «لینک مشترک»، لینک ورود لازم است."

        if self.join_url and self.platform_id and "join_url" not in errors:
            try:
                validate_https_url(self.join_url, self.platform.allowed_domains)
            except ValidationError as error:
                errors["join_url"] = error.messages

        if self.credentials_lead_hours and self.access_mode != self.AccessMode.PERSONAL:
            errors["credentials_lead_hours"] = "این گزینه فقط برای «جدا برای هر دانش‌آموز» است."

        if self.class_subject_id and self.subject_id and self.class_subject.subject_id != self.subject_id:
            errors["subject"] = "این درس با «درس کلاس» انتخاب‌شده یکی نیست."
        return errors

    def fill_subject(self):
        if self.class_subject_id and not self.subject_id:
            self.subject_id = self.class_subject.subject_id
