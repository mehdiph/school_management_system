"""
Admin forms. A non-superuser admin is branch-scoped (``core.services.access``)
and may only target their own branches (D23): ``audience.targets_problems``
decides, whatever the browser sent.
"""

import jdatetime
from django import forms
from django.core.exceptions import ValidationError
from django_jalali import forms as jforms
from django_jalali.admin.widgets import AdminjDateWidget
from django.db.models import Q
from django.utils import timezone
from django.utils.html import format_html

from core.moments import format_jalali_datetime, parse_jalali_datetime
from core.services import access
from core.templatetags.jalali_tags import fa_digits
from school.models import Branch, Grade, SchoolClass
from student.models.student_enrollment import StudentEnrollment
from student.models.student_profile import StudentProfile

from . import audience
from .pickers import pickable_students
from .models import Announcement, OnlineEvent, OnlineEventAccess, OnlineEventLink, OnlinePlatform, OnlineSeries, StudentGroup
from .models.link import SHARED_LINK_WARNING
from .models.series import WEEKDAYS, WEEKEND
from .validators import clean_url, validate_https_url

MOMENT_HELP = "به تاریخ شمسی و ساعت تهران، مثل ۱۴۰۵/۰۹/۱۲ ۱۰:۳۰."


class MomentField(forms.CharField):
    """A Jalali date and time typed as text, the same way as the blog's publish form."""

    widget = forms.TextInput(attrs={"dir": "ltr", "placeholder": "1405/09/12 10:30", "size": 20})

    def prepare_value(self, value):
        if value and not isinstance(value, str):
            return format_jalali_datetime(value)
        return value

    def to_python(self, value):
        value = super().to_python(value)
        if not value:
            return None
        moment = parse_jalali_datetime(value)
        if moment is None:
            raise ValidationError("تاریخ و ساعت معتبر نیست (قالب: ۱۴۰۵/۰۹/۱۲ ۱۰:۳۰).")
        return moment

    def has_changed(self, initial, data):
        return self.prepare_value(initial) != format_jalali_datetime(parse_jalali_datetime(data))


class DayField(MomentField):
    """A Jalali day typed as text; the value is a ``jdatetime.date``."""

    widget = forms.TextInput(attrs={"dir": "ltr", "placeholder": "1405/09/12", "size": 12})

    def prepare_value(self, value):
        if value and not isinstance(value, str):
            return f"{value.year}/{value.month:02}/{value.day:02}"
        return value

    def to_python(self, value):
        value = forms.CharField.to_python(self, value)
        if not value:
            return None
        moment = parse_jalali_datetime(value)
        if moment is None or ":" in value:
            raise ValidationError("تاریخ معتبر نیست (قالب: ۱۴۰۵/۰۹/۱۲).")
        return jdatetime.date.fromgregorian(date=timezone.localtime(moment).date())

    def has_changed(self, initial, data):
        try:
            return (initial or None) != self.to_python(data)
        except ValidationError:
            return True


class AudienceFormMixin:
    """The shared audience part of the event and announcement forms (D3, D23)."""

    #: A panel author's ``permissions.PanelScope``: only their classes, superuser or not (Phase 2, D20).
    scope = None

    def setup_audience(self, request, scope=None):
        self.request = request
        self.scope = scope
        if scope is not None:
            self.fields["classes"].queryset = scope.classes()
            return
        user = request.user if request else None
        restricted = user is not None and not user.is_superuser
        allowed = access.get_accessible_branch_ids(user, request=request) if restricted else None

        classes = SchoolClass.objects.filter(year__is_current=True, is_active=True)
        branches = Branch.objects.filter(is_active=True)
        if restricted:
            classes = classes.filter(branch__in=allowed)
            branches = branches.filter(pk__in=allowed)
        selected = self.instance.classes.all() if self.instance.pk else SchoolClass.objects.none()

        # Students: who the picker offers, plus whoever is already selected (they may have left since).
        # A forged id outside this set is "not a valid choice"; targets_problems checks branches again.
        for name in ("students", "excluded_students"):
            if name in self.fields:
                chosen = getattr(self.instance, name).all() if self.instance.pk else StudentProfile.objects.none()
                self.fields[name].queryset = StudentProfile.objects.filter(
                    Q(pk__in=pickable_students(request).values("pk")) | Q(pk__in=chosen.values("pk"))
                ).select_related("user")

        if "groups" in self.fields:
            # Usable groups in the admin's branches, plus those already selected (they may be inactive since).
            groups = StudentGroup.objects.usable()
            if restricted:
                groups = groups.filter(branch__in=allowed)
            chosen = self.instance.groups.all() if self.instance.pk else StudentGroup.objects.none()
            self.fields["groups"].queryset = (
                StudentGroup.objects.filter(Q(pk__in=groups.values("pk")) | Q(pk__in=chosen.values("pk")))
                .select_related("branch")
            )
        if "branches" in self.fields:
            self.fields["branches"].queryset = branches.order_by("order", "name")
        if "grades" in self.fields:
            self.fields["grades"].queryset = Grade.objects.filter(is_active=True).order_by("level")
        if "classes" in self.fields:
            self.fields["classes"].queryset = (
                SchoolClass.objects.filter(Q(pk__in=classes) | Q(pk__in=selected))
                .select_related("grade", "branch")
                .order_by("branch__order", "grade__level", "section")
            )
        if restricted and "is_whole_school" in self.fields:
            self.fields["is_whole_school"].disabled = True
            self.fields["is_whole_school"].help_text = "فقط مدیر کل می‌تواند «کل مدرسه» را انتخاب کند."

    def clean_audience(self, cleaned):
        if self.scope is not None:
            chosen = cleaned.get("classes")
            if chosen is not None and not {c.pk for c in chosen} <= self.scope.class_ids:
                self.add_error("classes", "به همه‌ی این کلاس‌ها دسترسی ندارید.")
            return
        whole = cleaned.get("is_whole_school")
        branches = cleaned.get("branches") or []
        grades = cleaned.get("grades") or []
        classes = cleaned.get("classes") or []
        students = cleaned.get("students") or []
        excluded = cleaned.get("excluded_students") or []
        groups = cleaned.get("groups") or []

        if whole and (branches or grades or classes or students or groups):
            self.add_error("is_whole_school", "«کل مدرسه» با شعبه، پایه، کلاس، گروه یا دانش‌آموز با هم انتخاب نمی‌شود.")
        both = {s.pk for s in students} & {s.pk for s in excluded}
        if both:
            self.add_error("excluded_students", "یک دانش‌آموز نمی‌تواند هم انتخاب و هم مستثنا شده باشد.")

        user = self.request.user if self.request else None
        if user is not None and not user.is_superuser:
            problems = audience.targets_problems(
                is_whole_school=whole,
                branch_ids=[b.pk for b in branches],
                grade_ids=[g.pk for g in grades],
                class_ids=[c.pk for c in classes],
                student_ids=[s.pk for s in students],
                excluded_ids=[s.pk for s in excluded],
                group_ids=[g.pk for g in groups],
                allowed=access.get_accessible_branch_ids(user, request=self.request),
            )
            for name, message in problems.items():
                self.add_error(name if name in self.fields else None, message)


class OnlineEventAdminForm(AudienceFormMixin, forms.ModelForm):
    start_at = MomentField(label="شروع", help_text=MOMENT_HELP)
    end_at = MomentField(label="پایان", help_text=MOMENT_HELP)
    #: Listed only for admins with ``add_announcement``, on the change page (D12).
    urgent_announcement = forms.BooleanField(
        label="ساختن اطلاعیه‌ی فوری برای مخاطبان این رویداد",
        required=False,
    )
    URGENT_HELP = (
        "فقط اگر زمان، لینک یا وضعیت تغییر کند و رویداد در {hours} ساعت آینده شروع شود ساخته می‌شود؛ "
        "اطلاعیه تا پایان رویداد نمایش داده می‌شود و هیچ لینک یا رمزی در آن نیست."
    )

    class Meta:
        model = OnlineEvent
        fields = "__all__"

    def __init__(self, *args, request=None, scope=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.setup_audience(request, scope)
        if "platform" in self.fields:
            current = self.instance.platform_id
            self.fields["platform"].queryset = OnlinePlatform.objects.filter(Q(is_active=True) | Q(pk=current))
        if "urgent_announcement" in self.fields:
            from .changes import urgent_hours

            self.fields["urgent_announcement"].help_text = self.URGENT_HELP.format(hours=fa_digits(urgent_hours()))

    def clean(self):
        cleaned = super().clean()
        self.clean_audience(cleaned)
        return cleaned


class OnlineSeriesAdminForm(AudienceFormMixin, forms.ModelForm):
    """A weekly class: the event's details, weekdays and one time, a date range in one academic year (D2, D6)."""

    weekdays = forms.TypedMultipleChoiceField(
        label="روزهای هفته",
        choices=WEEKDAYS,
        coerce=int,
        widget=forms.CheckboxSelectMultiple,
        help_text="پنج‌شنبه و جمعه هم مجاز است؛ تعطیلی‌های تقویم مدرسه در این دو روز اثری ندارد.",
    )
    start_time = forms.TimeField(label="ساعت شروع", widget=forms.TimeInput(format="%H:%M", attrs={"dir": "ltr", "size": 6}))
    end_time = forms.TimeField(label="ساعت پایان", widget=forms.TimeInput(format="%H:%M", attrs={"dir": "ltr", "size": 6}))
    start_date = jforms.jDateField(label="از تاریخ", widget=AdminjDateWidget)
    end_date = jforms.jDateField(label="تا تاریخ", widget=AdminjDateWidget)

    class Meta:
        model = OnlineSeries
        fields = "__all__"

    def __init__(self, *args, request=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.setup_audience(request)
        if self.instance.pk and not self.is_bound:
            self.initial["weekdays"] = sorted(self.instance.weekday_set)
        if "platform" in self.fields:
            current = self.instance.platform_id
            self.fields["platform"].queryset = OnlinePlatform.objects.filter(Q(is_active=True) | Q(pk=current))

    def clean_weekdays(self):
        return "".join(str(day) for day in sorted(set(self.cleaned_data["weekdays"])))

    @property
    def includes_weekend(self):
        return bool({int(day) for day in self.cleaned_data.get("weekdays", "")} & WEEKEND)

    def clean(self):
        cleaned = super().clean()
        self.clean_audience(cleaned)
        return cleaned


class AnnouncementAdminForm(AudienceFormMixin, forms.ModelForm):
    visible_from = MomentField(label="نمایش از", help_text=MOMENT_HELP)
    visible_until = MomentField(label="نمایش تا", help_text=MOMENT_HELP)

    class Meta:
        model = Announcement
        fields = "__all__"

    def __init__(self, *args, request=None, scope=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.setup_audience(request, scope)

    def clean(self):
        cleaned = super().clean()
        self.clean_audience(cleaned)
        if cleaned.get("level") == Announcement.Level.URGENT:
            cleaned["is_dismissible"] = False
            self.instance.is_dismissible = False
        return cleaned


class StudentGroupAdminForm(forms.ModelForm):
    """
    A group's branch must be one of the admin's (D7); members are picked with
    the scoped autocomplete, and a member added now must be currently enrolled
    in the group's branch. Members already in the group stay valid if they have
    moved since; the member list shows them as «خارج از شعبه‌ی گروه».
    """

    class Meta:
        model = StudentGroup
        fields = ["name", "branch", "academic_year", "description", "is_active", "members"]

    def __init__(self, *args, request=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.request = request
        user = request.user if request else None
        self.restricted = user is not None and not user.is_superuser
        branches = Branch.objects.filter(is_active=True)
        if self.restricted:
            branches = branches.filter(pk__in=access.get_accessible_branch_ids(user, request=request))
        current = self.instance.branch_id
        if "branch" in self.fields:
            self.fields["branch"].queryset = Branch.objects.filter(Q(pk__in=branches.values("pk")) | Q(pk=current)).order_by("order", "name")
        if "academic_year" in self.fields and not self.instance.pk:
            from school.models import AcademicYear

            self.fields["academic_year"].initial = AcademicYear.objects.filter(is_current=True).order_by("-start_date").first()
        if "members" in self.fields:
            chosen = self.instance.members.all() if self.instance.pk else StudentProfile.objects.none()
            self.fields["members"].queryset = StudentProfile.objects.filter(
                Q(pk__in=pickable_students(request).values("pk")) | Q(pk__in=chosen.values("pk"))
            ).select_related("user")

    def clean(self):
        cleaned = super().clean()
        branch = cleaned.get("branch")
        members = cleaned.get("members")
        if branch is None or members is None:
            return cleaned
        before = set(self.instance.members.values_list("pk", flat=True)) if self.instance.pk else set()
        added = {student.pk for student in members} - before
        if added:
            inside = set(
                StudentEnrollment.objects.current()
                .filter(student__in=added, school_class__branch=branch)
                .values_list("student_id", flat=True)
            )
            if added - inside:
                self.add_error("members", "عضو تازه باید دانش‌آموز فعلی همین شعبه باشد.")
        return cleaned


class StudentLabelWidget(forms.HiddenInput):
    """An existing row's student: the name, with no per-row query for a picker's option."""

    def __init__(self, label, attrs=None):
        super().__init__(attrs)
        self.label = label

    @property
    def is_hidden(self):
        return False

    def render(self, name, value, attrs=None, renderer=None):
        return format_html("{}{}", super().render(name, value, attrs, renderer), self.label)


class OnlineEventAccessForm(forms.ModelForm):
    """
    A secret is never put back into the page: a blank field keeps what is stored
    (D15), so staff can enter or replace one without being able to read it.
    """

    url = forms.CharField(
        label="لینک شخصی",
        required=False,
        max_length=2000,
        widget=forms.TextInput(attrs={"dir": "ltr", "autocomplete": "off", "size": 20}),
    )
    password = forms.CharField(
        label="رمز عبور",
        required=False,
        max_length=200,
        widget=forms.PasswordInput(render_value=False, attrs={"dir": "ltr", "autocomplete": "new-password", "size": 14}),
    )
    access_code = forms.CharField(
        label="کد دسترسی",
        required=False,
        max_length=200,
        widget=forms.PasswordInput(render_value=False, attrs={"dir": "ltr", "autocomplete": "off", "size": 14}),
    )

    #: Set by the admin: the logged-in request, and the owner (event or series) of a new row.
    request = None
    parent_event = None
    #: Set by the access row's add page: the student must be in the event's audience.
    require_audience = False

    class Meta:
        model = OnlineEventAccess
        fields = ["student", "url", "username", "password", "access_code", "note"]
        widgets = {
            "username": forms.TextInput(attrs={"dir": "ltr", "autocomplete": "off", "size": 14}),
            "note": forms.TextInput(attrs={"size": 18}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk and "student" in self.fields:
            field = self.fields["student"]
            field.disabled = True
            field.widget = StudentLabelWidget(label=self.instance.student)
        stored = {
            "url": self.instance.url_encrypted,
            "password": self.instance.password_encrypted,
            "access_code": self.instance.access_code_encrypted,
        }
        for name, value in stored.items():
            if value and name in self.fields:
                self.fields[name].widget.attrs["placeholder"] = "ثبت شده"

    def _event(self):
        """The row's owner: an event, or a weekly series (Phase 2, D3)."""

        if self.parent_event is not None:
            return self.parent_event
        return self.instance.owner if self.instance.owner_id else None

    def clean_student(self):
        student = self.cleaned_data["student"]
        request = self.request
        if request is not None and not request.user.is_superuser and not self.instance.pk:
            allowed = access.get_accessible_branch_ids(request.user, request=request)
            inside = StudentEnrollment.objects.current().filter(student=student, school_class__branch__in=allowed)
            if not inside.exists():
                raise ValidationError("این دانش‌آموز در شعبه‌های شما نیست.")
        event = self._event()
        if self.require_audience and event is not None and not self.instance.pk:
            if not audience.reached_enrollments(event).filter(student=student).exists():
                raise ValidationError("این دانش‌آموز جزو مخاطبان این رویداد نیست.")
            if OnlineEventAccess.objects.of(event).live().filter(student=student).exists():
                raise ValidationError("برای این دانش‌آموز در این رویداد ردیف ثبت شده است.")
        return student

    def clean_url(self):
        url = clean_url(self.cleaned_data["url"])
        if url:
            event = self._event()
            platform = event.platform if event is not None and event.platform_id else None
            validate_https_url(url, platform.allowed_domains if platform else "")
        return url

    def clean(self):
        cleaned = super().clean()
        if self.parent_event is not None and not self.instance.owner_id:
            self.instance.set_owner(self.parent_event)  # the add page: the owner isn't a form field
        if not self.instance.pk and self.instance.owner_id and cleaned.get("student"):
            # A cleared row counts as none (Phase 3, D9) but still holds the student's place: fill it again.
            cleared = OnlineEventAccess.objects.of(self.instance.owner).filter(
                student=cleaned["student"], cleared_at__isnull=False
            ).first()
            self.instance = cleared or self.instance
        has_input = any(cleaned.get(name) for name in ("url", "username", "password", "access_code"))
        has_stored = any((self.instance.url_encrypted, self.instance.password_encrypted, self.instance.access_code_encrypted))
        if not has_input and not has_stored:
            raise ValidationError("لینک، نام کاربری، رمز یا کد لازم است؛ فقط «توضیح» کافی نیست.")
        return cleaned

    @property
    def changes_way_in(self):
        """A new row, or a new link, password, code or username: the student should notice (D9). Ask before saving."""

        if not self.instance.pk or "username" in self.changed_data:
            return True
        return any(self.cleaned_data.get(name) for name in ("url", "password", "access_code"))

    def save(self, commit=True):
        self.instance.set_secrets(
            url=self.cleaned_data.get("url"),
            password=self.cleaned_data.get("password"),
            access_code=self.cleaned_data.get("access_code"),
        )
        if self.request is not None:
            self.instance.updated_by = self.request.user
        return super().save(commit)


class EventLinkForm(forms.ModelForm):
    """A recording or «کارنامه» of an event, in the admin and the panels (Phase 3, D1, D2)."""

    available_until = DayField(
        label="قابل دیدن تا", required=False, help_text=OnlineEventLink._meta.get_field("available_until").help_text
    )

    class Meta:
        model = OnlineEventLink
        fields = ["kind", "title", "url", "available_until"]
        widgets = {"url": forms.TextInput(attrs={"dir": "ltr", "autocomplete": "off", "size": 60})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["kind"].help_text = f"«کارنامه»: {SHARED_LINK_WARNING}"
        self.fields["title"].required = False
        self.fields["title"].help_text = "برای «کارنامه» لازم نیست."

    def clean(self):
        cleaned = super().clean()
        if not cleaned.get("title"):
            if cleaned.get("kind") == OnlineEventLink.Kind.RESULTS:
                cleaned["title"] = OnlineEventLink.Kind.RESULTS.label
            else:
                self.add_error("title", "برای ضبط، عنوان بنویسید؛ مثلاً «بخش اول کلاس».")
        return cleaned


class AccessImportForm(forms.Form):
    file = forms.FileField(
        label="فایل اکسل",
        help_text="فایل xlsx ساخته‌شده از روی قالب همین رویداد.",
        widget=forms.ClearableFileInput(attrs={"accept": ".xlsx"}),
    )
