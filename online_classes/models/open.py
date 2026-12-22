from django.db import models

#: Granted by hand; with branch access it shows who opened a link or acknowledged a banner (Phase 2, D14, D15).
OPEN_REPORT_PERMISSION = "online_classes.view_open_report"


class OnlineEventOpen(models.Model):
    """
    A student opened an event's link through «ورود» (Phase 2, D13): one row
    per pair, counted. Opening a link doesn't mean attending the class.
    """

    event = models.ForeignKey(
        "online_classes.OnlineEvent", on_delete=models.CASCADE, related_name="opens", verbose_name="رویداد"
    )
    student = models.ForeignKey(
        "student.StudentProfile", on_delete=models.CASCADE, related_name="+", verbose_name="دانش‌آموز"
    )
    first_opened_at = models.DateTimeField(verbose_name="اولین باز کردن")
    last_opened_at = models.DateTimeField(verbose_name="آخرین باز کردن")
    count = models.PositiveIntegerField(default=1, verbose_name="تعداد")

    class Meta:
        verbose_name = "باز کردن لینک"
        verbose_name_plural = "باز کردن لینک‌ها"
        permissions = [
            ("view_open_report", "می‌تواند گزارش باز کردن لینک‌ها و تأیید اطلاعیه‌ها را ببیند"),
        ]
        constraints = [
            models.UniqueConstraint(fields=["event", "student"], name="unique_online_open_per_student"),
        ]

    def __str__(self):
        return f"باز کردن #{self.pk}"
