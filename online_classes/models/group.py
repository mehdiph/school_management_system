from django.conf import settings
from django.db import models
from django_jalali.db import models as jmodels


class StudentGroupQuerySet(models.QuerySet):
    def usable(self):
        """Groups an audience can target: active, of the current academic year (D7)."""

        return self.filter(is_active=True, academic_year__is_current=True)


class StudentGroup(models.Model):
    """
    An admin-defined set of students across classes, e.g. an olympiad or an
    extra class (Phase 2, D7). A group is one more audience target; the
    current-enrolment rule still applies to its members, so a member who has
    left receives nothing. The branch decides which admins may use and edit it.
    """

    name = models.CharField(max_length=120, verbose_name="نام")
    branch = models.ForeignKey(
        "school.Branch", on_delete=models.PROTECT, related_name="+", verbose_name="شعبه"
    )
    academic_year = models.ForeignKey(
        "school.AcademicYear", on_delete=models.PROTECT, related_name="+", verbose_name="سال تحصیلی"
    )
    members = models.ManyToManyField(
        "student.StudentProfile", blank=True, related_name="+", verbose_name="اعضا"
    )
    description = models.CharField(max_length=300, blank=True, verbose_name="توضیح")
    is_active = models.BooleanField(
        default=True, verbose_name="فعال", help_text="گروه غیرفعال در مخاطبان هیچ کلاس یا اطلاعیه‌ای حساب نمی‌شود."
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, editable=False,
        related_name="+", verbose_name="ثبت‌کننده",
    )
    created_at = jmodels.jDateTimeField(auto_now_add=True, verbose_name="تاریخ ایجاد")
    updated_at = jmodels.jDateTimeField(auto_now=True, verbose_name="آخرین بروزرسانی")

    objects = StudentGroupQuerySet.as_manager()

    class Meta:
        verbose_name = "گروه دانش‌آموزی"
        verbose_name_plural = "گروه‌های دانش‌آموزی"
        ordering = ["name", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["academic_year", "branch", "name"], name="unique_student_group_name_per_branch_year"
            ),
        ]

    def __str__(self):
        return f"{self.name} · {self.branch.name}" if self.branch_id else self.name
