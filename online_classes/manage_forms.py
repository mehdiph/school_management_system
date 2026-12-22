"""
The panels' forms (Phase 2, Part B, D25): the admin's forms with fewer fields
and a ``PanelScope`` in place of the branch rules. A field left out here can't
be posted: ``Meta.fields`` decides, not the page.
"""

from django import forms

from core.templatetags.jalali_tags import fa_digits

from student.models import StudentProfile

from . import audience
from .forms import OnlineEventAccessForm, OnlineEventAdminForm
from .models import OnlineEvent, OnlineEventAccess


def class_label(school_class):
    return fa_digits(f"{school_class.grade.name} {school_class.section} · {school_class.branch.name}")


def lesson_label(class_subject):
    return f"{class_subject.subject.name} · {class_label(class_subject.school_class)}"


class PanelFormMixin:
    """The class checkboxes, the shell's input class and the page's sections."""

    #: ``((title, (field, ...)), ...)``: the order of the page.
    SECTIONS = ()

    def setup_panel(self, input_class):
        classes = self.fields["classes"]
        classes.required = True
        classes.error_messages["required"] = "حداقل یک کلاس را انتخاب کنید."
        classes.label_from_instance = class_label
        for field in self.fields.values():
            if not isinstance(field.widget, (forms.CheckboxInput, forms.CheckboxSelectMultiple)):
                field.widget.attrs["class"] = f"{field.widget.attrs.get('class', '')} {input_class}".strip()

    @property
    def sections(self):
        return [
            (title, [self[name] for name in names if name in self.fields])
            for title, names in self.SECTIONS
        ]


class EventForm(PanelFormMixin, OnlineEventAdminForm):
    urgent_announcement = None  # D25: no «فوری» in the panels

    SECTIONS = (
        ("کلاس یا آزمون", ("title", "event_type", "platform", "start_at", "end_at", "class_subject", "description")),
        ("مخاطبان", ("classes",)),
        ("نحوه‌ی ورود", ("access_mode", "join_url", "join_lead_minutes", "credentials_lead_hours")),
        ("وضعیت", ("status", "status_note", "is_active")),
    )

    class Meta:
        model = OnlineEvent
        fields = (
            "title", "event_type", "class_subject", "platform", "start_at", "end_at", "description", "classes",
            "access_mode", "join_url", "join_lead_minutes", "credentials_lead_hours", "status", "status_note",
            "is_active",
        )
        widgets = {
            "classes": forms.CheckboxSelectMultiple,
            "description": forms.Textarea(attrs={"rows": 4}),
            "join_url": forms.TextInput(attrs={"dir": "ltr", "autocomplete": "off"}),
        }

    def __init__(self, *args, scope, input_class="", **kwargs):
        super().__init__(*args, scope=scope, **kwargs)
        if scope.is_teacher:
            lesson = self.fields["class_subject"]
            lesson.queryset = scope.class_subjects()
            lesson.label = "درس"
            lesson.empty_label = "بدون درس مشخص"
            lesson.label_from_instance = lesson_label
        else:
            del self.fields["class_subject"]  # the teacher's own lesson (D25)
        self.setup_panel(input_class)

    def clean(self):
        cleaned = super().clean()
        lesson, classes = cleaned.get("class_subject"), cleaned.get("classes")
        if lesson is not None and classes is not None and lesson.school_class_id not in {c.pk for c in classes}:
            self.add_error("class_subject", "کلاس این درس را هم در «کلاس‌ها» انتخاب کنید.")
        if "class_subject" in self.changed_data:
            self.instance.subject = None  # filled again from the lesson on save
        return cleaned


class AccessForm(OnlineEventAccessForm):
    """One student's way in, for the author's own event (D22): a new row only for a student of the audience."""

    require_audience = True

    def __init__(self, *args, event, request, input_class="", **kwargs):
        super().__init__(*args, **kwargs)
        self.parent_event, self.request = event, request
        if not self.instance.pk:
            student = self.fields["student"]
            student.queryset = (
                StudentProfile.objects.filter(pk__in=audience.reached_enrollments(event).order_by().values("student"))
                .exclude(pk__in=OnlineEventAccess.objects.of(event).values("student"))
                .select_related("user")
                .order_by("user__last_name", "user__first_name", "pk")
            )
            student.empty_label = "انتخاب کنید"
            student.label_from_instance = lambda s: f"{s.user.get_full_name()} ({s.student_code or '—'})"
        for field in self.fields.values():
            field.widget.attrs["class"] = input_class
