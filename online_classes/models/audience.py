from django.db import models


class AudienceTargets(models.Model):
    """
    Who an event or an announcement is for (D2, D3). Only
    ``online_classes.audience`` reads these fields; no page filters an
    audience on its own. Nothing selected means nobody.
    """

    is_whole_school = models.BooleanField(default=False, verbose_name="کل مدرسه")
    branches = models.ManyToManyField("school.Branch", blank=True, related_name="+", verbose_name="شعبه‌ها")
    grades = models.ManyToManyField("school.Grade", blank=True, related_name="+", verbose_name="پایه‌ها")
    classes = models.ManyToManyField("school.SchoolClass", blank=True, related_name="+", verbose_name="کلاس‌ها")
    students = models.ManyToManyField(
        "student.StudentProfile", blank=True, related_name="+", verbose_name="دانش‌آموزان"
    )
    groups = models.ManyToManyField(
        "online_classes.StudentGroup",
        blank=True,
        related_name="+",
        limit_choices_to={"is_active": True, "academic_year__is_current": True},
        verbose_name="گروه‌ها",
    )
    excluded_students = models.ManyToManyField(
        "student.StudentProfile", blank=True, related_name="+", verbose_name="دانش‌آموزان مستثنا"
    )

    class Meta:
        abstract = True
