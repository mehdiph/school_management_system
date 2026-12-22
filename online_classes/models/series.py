from datetime import datetime, timedelta

from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone
from django_jalali.db import models as jmodels

from scheduling.utils import persian_weekday

from .audience import AudienceTargets
from .details import EventDetails

#: Saturday=0 … Friday=6, as ``scheduling.utils.persian_weekday`` counts (D6: Thursday and Friday allowed).
WEEKDAYS = (
    (0, "شنبه"),
    (1, "یکشنبه"),
    (2, "دوشنبه"),
    (3, "سه‌شنبه"),
    (4, "چهارشنبه"),
    (5, "پنج‌شنبه"),
    (6, "جمعه"),
)
WEEKEND = frozenset({5, 6})


def _gregorian(value):
    return value.togregorian() if hasattr(value, "togregorian") else value


class OnlineSeries(EventDetails, AudienceTargets):
    """
    A weekly online class (Phase 2, D1): the same details, time and audience on
    some weekdays across a date range. Saving it generates concrete
    ``OnlineEvent`` occurrences (``online_classes.series.sync_series``), which
    can be edited or cancelled one by one. One time for all its weekdays: a
    class at different times on different days is two series (D2).
    """

    platform = models.ForeignKey(
        "online_classes.OnlinePlatform",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="series",
        verbose_name="پلتفرم",
    )
    weekdays = models.CharField(
        max_length=7,
        verbose_name="روزهای هفته",
        help_text="شماره‌ی روزها از شنبه=۰ تا جمعه=۶؛ در فرم با تیک انتخاب می‌شود.",
    )
    start_time = models.TimeField(verbose_name="ساعت شروع")
    end_time = models.TimeField(verbose_name="ساعت پایان")
    start_date = jmodels.jDateField(verbose_name="از تاریخ")
    end_date = jmodels.jDateField(verbose_name="تا تاریخ")
    academic_year = models.ForeignKey(
        "school.AcademicYear", on_delete=models.PROTECT, editable=False, related_name="+", verbose_name="سال تحصیلی"
    )
    cancel_on_unplanned = models.BooleanField(
        default=False,
        verbose_name="در تعطیلی‌های غیرمنتظره لغو شود",
        help_text="کلاس آنلاین معمولاً در تعطیلی غیرمنتظره (آلودگی هوا، برف) برگزار می‌شود. فقط اگر در آن روزها "
                  "هم نباید برگزار شود تیک بزنید. تعطیل رسمی در هر حال جلسه را لغو می‌کند.",
    )
    is_active = models.BooleanField(
        default=True,
        verbose_name="فعال",
        help_text="غیرفعال کردن سری، جلسه‌های آینده‌اش را (جز آن‌هایی که جداگانه ویرایش شده‌اند) غیرفعال می‌کند.",
    )
    created_at = jmodels.jDateTimeField(auto_now_add=True, verbose_name="تاریخ ایجاد")
    updated_at = jmodels.jDateTimeField(auto_now=True, verbose_name="آخرین بروزرسانی")

    class Meta:
        verbose_name = "کلاس آنلاین هفتگی"
        verbose_name_plural = "کلاس‌های آنلاین هفتگی"
        ordering = ["-start_date", "-pk"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(end_time__gt=models.F("start_time")), name="online_series_end_after_start_time"
            ),
            models.CheckConstraint(
                condition=models.Q(end_date__gte=models.F("start_date")), name="online_series_range_in_order"
            ),
        ]

    def __str__(self):
        return self.title

    # ---------------------------------------------------------------- dates

    @property
    def weekday_set(self):
        return {int(char) for char in self.weekdays if char.isdigit()}

    @property
    def weekday_labels(self):
        return "، ".join(label for number, label in WEEKDAYS if number in self.weekday_set)

    def dates(self):
        """Every date of the range on one of the weekdays, as Gregorian dates."""

        day, last = _gregorian(self.start_date), _gregorian(self.end_date)
        days = self.weekday_set
        while day <= last:
            if persian_weekday(day) in days:
                yield day
            day += timedelta(days=1)

    def moments_on(self, day):
        """``(start, end)`` of the occurrence on ``day``, aware in Tehran time."""

        start = timezone.make_aware(datetime.combine(day, self.start_time))
        end = timezone.make_aware(datetime.combine(day, self.end_time))
        return start, end

    # ---------------------------------------------------------------- rules

    def clean(self):
        from academic_calendar.services import academic_year_for

        errors = self.details_errors()
        if not self.weekday_set:
            errors["weekdays"] = "حداقل یک روز هفته را انتخاب کنید."
        if self.start_time and self.end_time and self.end_time <= self.start_time:
            errors["end_time"] = "ساعت پایان باید بعد از ساعت شروع باشد."
        if self.start_date and self.end_date:
            if _gregorian(self.end_date) < _gregorian(self.start_date):
                errors["end_date"] = "«تا تاریخ» نباید قبل از «از تاریخ» باشد."
            else:
                year = academic_year_for(self.start_date)
                if year is None:
                    errors["start_date"] = "این تاریخ در هیچ سال تحصیلی ثبت‌شده‌ای نیست."
                elif academic_year_for(self.end_date) != year:
                    errors["end_date"] = f"بازه‌ی سری باید در یک سال تحصیلی ({year}) باشد."
                else:
                    self.academic_year = year
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        self.weekdays = "".join(str(day) for day in sorted(self.weekday_set))
        self.fill_subject()
        super().save(*args, **kwargs)
