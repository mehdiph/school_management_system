"""
Who an event or an announcement reaches (D2, D3): the only code that reads the
audience fields.

    shown = whole school
            OR the student is listed
            OR the student's class is listed
            OR the student is a member of a listed group (active, current year)
            OR (a branch or grade is selected
                AND the student's branch matches, if any branches are selected
                AND the student's grade matches, if any grades are selected)
    then remove excluded students (exclusion always wins)

Nothing selected means nobody. Both directions (``visible_to``, one student's
items; ``reached_enrollments``, one item's students) start from the student's
current enrolment, so a class change takes effect on the next page load, and a
test holds them to the same answer. A custom group (Phase 2, D7) is one more
many-to-many on ``AudienceTargets`` and one more term here.
"""

from dataclasses import dataclass, field

from django.db.models import Count, Exists, OuterRef, Q, Subquery
from django.utils import timezone

from school.models import SchoolClass
from student.models.student_enrollment import StudentEnrollment

ALL_TARGET_FIELDS = ("branches", "grades", "classes", "students", "groups", "excluded_students")
#: The targets that add students; ``excluded_students`` only removes them.
POSITIVE_TARGET_FIELDS = ALL_TARGET_FIELDS[:-1]
#: The form fields of an audience, «کل مدرسه» included.
AUDIENCE_FORM_FIELDS = ("is_whole_school",) + ALL_TARGET_FIELDS


def _usable_group_members():
    """Membership rows of groups an audience may count: active, of the current year (D7)."""

    from .models import StudentGroup  # models import this module

    return StudentGroup.members.through.objects.filter(
        studentgroup__is_active=True, studentgroup__academic_year__is_current=True
    )


def _rows(model, field, **lookups):
    """The ``field`` many-to-many rows of the outer item, as a subquery."""

    through = getattr(model, field).through
    return through.objects.filter(**{model._meta.model_name: OuterRef("pk"), **lookups})


def _exists(model, field, **lookups):
    return Exists(_rows(model, field, **lookups))


# ----------------------------------------------------------------------
# One student -> their items
# ----------------------------------------------------------------------

def visible_to(queryset, enrollment):
    """Narrows ``queryset`` to the items a current enrolment receives. ``None``: nothing. One query."""

    if enrollment is None:
        return queryset.none()

    model = queryset.model
    school_class = enrollment.school_class
    any_branch = _exists(model, "branches")
    any_grade = _exists(model, "grades")
    in_branch = _exists(model, "branches", branch_id=school_class.branch_id)
    in_grade = _exists(model, "grades", grade_id=school_class.grade_id)

    in_group = _exists(
        model, "groups",
        studentgroup__in=_usable_group_members().filter(studentprofile_id=enrollment.student_id).values("studentgroup_id"),
    )

    return queryset.filter(
        Q(is_whole_school=True)
        | Q(_exists(model, "students", studentprofile_id=enrollment.student_id))
        | Q(_exists(model, "classes", schoolclass_id=school_class.pk))
        | Q(in_group)
        | (Q(in_branch) & (~Q(any_grade) | Q(in_grade)))
        | (~Q(any_branch) & Q(in_grade))
    ).filter(~_exists(model, "excluded_students", studentprofile_id=enrollment.student_id))


# ----------------------------------------------------------------------
# One item -> its students
# ----------------------------------------------------------------------

def _target_rows(item, field):
    """The item's ``field`` rows as a subquery: nothing is read until the outer query runs."""

    through = getattr(type(item), field).through
    return through.objects.filter(**{type(item)._meta.model_name: item.pk})


def _target_ids(item, field):
    column = getattr(type(item), field).field.m2m_reverse_name()
    return _target_rows(item, field).values(column)


def reached_enrollments(item):
    """
    The current enrolments a saved item reaches (the admin's counts and lists,
    the import). One query: the targets are subqueries, not lists read first.
    """

    enrollments = StudentEnrollment.objects.current()

    if not item.is_whole_school:
        any_branch = Exists(_target_rows(item, "branches"))
        any_grade = Exists(_target_rows(item, "grades"))
        by_group = (
            (Q(any_branch) | Q(any_grade))
            & (~Q(any_branch) | Q(school_class__branch__in=_target_ids(item, "branches")))
            & (~Q(any_grade) | Q(school_class__grade__in=_target_ids(item, "grades")))
        )
        in_groups = _usable_group_members().filter(
            studentgroup__in=_target_ids(item, "groups")
        ).values("studentprofile_id")
        enrollments = enrollments.filter(
            Q(student__in=_target_ids(item, "students"))
            | Q(school_class__in=_target_ids(item, "classes"))
            | Q(student__in=in_groups)
            | by_group
        )

    return (
        enrollments.exclude(student__in=_target_ids(item, "excluded_students"))
        .select_related("student__user", "school_class__grade", "school_class__branch")
        .order_by("student__user__last_name", "student__user__first_name", "pk")
    )


# ----------------------------------------------------------------------
# The admin's summary and lists: aggregated in the database, scoped (D1)
# ----------------------------------------------------------------------

def _scoped(item, branch_ids, class_ids=None):
    """
    ``reached_enrollments`` limited to ``branch_ids`` and ``class_ids`` (a panel's
    classes); ``None`` means no limit (every branch: a superuser).
    """

    enrollments = reached_enrollments(item)
    if branch_ids is not None:
        enrollments = enrollments.filter(school_class__branch__in=branch_ids)
    if class_ids is not None:
        enrollments = enrollments.filter(school_class__in=class_ids)
    return enrollments


def _access_rows(owner):
    """
    The rows a report on ``owner`` counts: own ones, and (for an occurrence)
    its series' (Phase 2, D3). A cleared row counts once the owner is over,
    since the student had a way in; before that the student has none (Phase 3, D9).
    """

    from .models import OnlineEventAccess, OnlineSeries  # models import this module
    from .series import has_ended

    now = timezone.now()
    over = has_ended(owner, now) if isinstance(owner, OnlineSeries) else owner.has_ended_at(now)
    rows = OnlineEventAccess.objects.applying_to(owner).filter(student=OuterRef("student_id"))
    return rows if over else rows.live()


@dataclass
class ClassCount:
    class_id: int
    grade: str
    section: str
    branch: str
    total: int
    missing: int = 0
    #: Students with a tracked row: opened the link (D14) or acknowledged the banner (D15).
    done: int = 0

    @property
    def label(self):
        return f"{self.grade} {self.section} · {self.branch}"

    @property
    def not_done(self):
        return self.total - self.done


@dataclass
class Breakdown:
    """Who an item reaches, per class, ordered by grade, section and branch. ``missing``: no access row."""

    classes: list = field(default_factory=list)
    with_access: bool = False
    tracked: bool = False

    @property
    def total(self):
        return sum(row.total for row in self.classes)

    @property
    def missing(self):
        return sum(row.missing for row in self.classes)

    @property
    def with_row(self):
        return self.total - self.missing

    @property
    def done(self):
        return sum(row.done for row in self.classes)

    @property
    def not_done(self):
        return self.total - self.done


def breakdown(item, branch_ids=None, event=None, tracked=None, class_ids=None):
    """
    One aggregate query, whatever the audience size. ``event``: a personal
    event or series, to count who has no access row (an occurrence counts its
    series' rows too); rows of students outside the audience aren't counted.
    ``tracked``: rows with a ``student`` (opens, acknowledgements) to count
    who has one, in the same query (Phase 2, D14, D15).
    """

    counts = {"total": Count("pk")}
    if event is not None:
        counts["missing"] = Count("pk", filter=~Q(Exists(_access_rows(event))))
    if tracked is not None:
        counts["done"] = Count("pk", filter=Q(Exists(tracked.filter(student=OuterRef("student_id")))))
    rows = (
        _scoped(item, branch_ids, class_ids)
        .order_by()
        .values(
            "school_class_id", "school_class__grade__name", "school_class__grade__level", "school_class__section",
            "school_class__branch__name", "school_class__branch__order",
        )
        .annotate(**counts)
        .order_by(
            "school_class__grade__level", "school_class__section", "school_class__branch__order",
            "school_class__branch__name",
        )
    )
    return Breakdown(
        classes=[
            ClassCount(
                class_id=row["school_class_id"],
                grade=row["school_class__grade__name"],
                section=row["school_class__section"],
                branch=row["school_class__branch__name"],
                total=row["total"],
                missing=row.get("missing", 0),
                done=row.get("done", 0),
            )
            for row in rows
        ],
        with_access=event is not None,
        tracked=tracked is not None,
    )


def students(item, branch_ids=None, event=None, tracked=None, tracked_fields=(), class_ids=None):
    """
    The list page's enrolments, ordered by class and name. With ``event``, each
    carries ``access_id`` (its row, or ``None``), so a page costs no query per
    student. With ``tracked`` (opens or acknowledgements), each carries
    ``tracked_<field>`` for every one of ``tracked_fields``, ``None`` without a row.
    """

    enrollments = _scoped(item, branch_ids, class_ids).order_by(
        "school_class__grade__level", "school_class__section", "school_class__branch__order",
        "student__user__last_name", "student__user__first_name", "pk",
    )
    if event is not None:
        enrollments = enrollments.annotate(access_id=Subquery(_access_rows(event).own_first().values("pk")[:1]))
    if tracked is not None:
        mine = tracked.filter(student=OuterRef("student_id"))
        enrollments = enrollments.annotate(**{
            f"tracked_{name}": Subquery(mine.values(name)[:1]) for name in tracked_fields
        })
    return enrollments


def has_targets(item):
    """False when nothing is selected, which means nobody sees it."""

    return item.is_whole_school or any(getattr(item, field).exists() for field in POSITIVE_TARGET_FIELDS)


# ----------------------------------------------------------------------
# Admin: what a branch-scoped (non-superuser) admin may see and change (D23)
# ----------------------------------------------------------------------

def _student_in_branches(ids):
    return StudentEnrollment.objects.current().filter(
        student=OuterRef("studentprofile_id"), school_class__branch__in=ids
    )


def touching_branches(queryset, branch_ids):
    """Items that reach these branches, whole-school ones included."""

    model = queryset.model
    return queryset.filter(
        Q(is_whole_school=True)
        | Q(_exists(model, "branches", branch__in=branch_ids))
        | Q(_exists(model, "classes", schoolclass__branch__in=branch_ids))
        | (Q(_exists(model, "grades")) & ~Q(_exists(model, "branches")))
        | Q(_exists(model, "students", studentprofile__enrollments__school_class__branch__in=branch_ids))
        | Q(_exists(model, "groups", studentgroup__branch__in=branch_ids))
    )


def touching_grade(queryset, grade_id):
    """Items that reach this grade, whole-school ones and those through a class included."""

    model = queryset.model
    return queryset.filter(
        Q(is_whole_school=True)
        | Q(_exists(model, "grades", grade_id=grade_id))
        | Q(_exists(model, "classes", schoolclass__grade_id=grade_id))
        | (Q(_exists(model, "branches")) & ~Q(_exists(model, "grades")))
        | Q(_exists(model, "students", studentprofile__enrollments__school_class__grade_id=grade_id))
        | Q(_exists(model, "groups", studentgroup__members__enrollments__school_class__grade_id=grade_id))
    )


def wholly_within(queryset, branch_ids):
    """
    Items a branch-scoped admin may change: every target inside these branches
    (a group counts by its own branch). Never a whole-school item, a grade with
    no branch (that is every branch), or an item with no target at all. ``targets_problems`` is the same rule
    for a form's unsaved values.
    """

    model = queryset.model
    return queryset.filter(
        Q(_exists(model, "branches")) | Q(_exists(model, "classes")) | Q(_exists(model, "students"))
        | Q(_exists(model, "groups")),
        is_whole_school=False,
    ).filter(
        Q(_exists(model, "branches")) | ~Q(_exists(model, "grades")),
    ).filter(
        ~Exists(_rows(model, "branches").exclude(branch__in=branch_ids)),
        ~Exists(_rows(model, "classes").exclude(schoolclass__branch__in=branch_ids)),
        ~Exists(_rows(model, "groups").exclude(studentgroup__branch__in=branch_ids)),
        ~Exists(_rows(model, "students").filter(~Exists(_student_in_branches(branch_ids)))),
        ~Exists(_rows(model, "excluded_students").filter(~Exists(_student_in_branches(branch_ids)))),
    )


def wholly_within_classes(queryset, class_ids):
    """
    Items a panel author may change (Phase 2, D21): classes only, at least one,
    all of them in ``class_ids``. Excluded students don't matter here: an
    exclusion only takes people away.
    """

    model = queryset.model
    return queryset.filter(
        _exists(model, "classes"),
        *(~_exists(model, name) for name in POSITIVE_TARGET_FIELDS if name != "classes"),
        ~Exists(_rows(model, "classes").exclude(schoolclass__in=class_ids)),
        is_whole_school=False,
    )


def reaches_classes(model, class_ids):
    """
    A condition on ``model``'s items: at least one current student of
    ``class_ids`` receives it (Phase 2, D28), by the rule at the top of this
    module. ``reached_enrollments`` limited to these classes isn't empty exactly
    when this holds, and a test keeps it so.
    """

    return _received_by(model, StudentEnrollment.objects.current().filter(school_class__in=class_ids))


def reaches_beyond_classes(model, class_ids):
    """The same condition for students of any other class (Phase 3, D3)."""

    return _received_by(model, StudentEnrollment.objects.current().exclude(school_class__in=class_ids))


def _received_by(model, enrollments):
    """A condition on ``model``'s items: at least one of ``enrollments`` receives it."""

    def rows(name, **lookups):  # the outer item's rows, seen from an enrolment
        through = getattr(model, name).through
        return Exists(through.objects.filter(**{model._meta.model_name: OuterRef(OuterRef("pk")), **lookups}))

    in_group = _usable_group_members().filter(
        studentprofile_id=OuterRef(OuterRef("student_id"))
    ).values("studentgroup_id")
    in_branch = Q(rows("branches", branch_id=OuterRef("school_class__branch_id")))
    in_grade = Q(rows("grades", grade_id=OuterRef("school_class__grade_id")))

    receiving = enrollments.exclude(
        rows("excluded_students", studentprofile_id=OuterRef("student_id"))
    )
    targeted = receiving.filter(
        Q(rows("students", studentprofile_id=OuterRef("student_id")))
        | Q(rows("classes", schoolclass_id=OuterRef("school_class_id")))
        | Q(rows("groups", studentgroup__in=in_group))
        | (in_branch & (~Q(rows("grades")) | in_grade))
        | (~Q(rows("branches")) & in_grade)
    )
    return (Q(is_whole_school=True) & Q(Exists(receiving))) | Q(Exists(targeted))


def excluded_in_classes(item):
    """
    The excluded students an author may see and bring back (Phase 2, D24): those
    currently enrolled in the item's own classes. Anyone else (excluded by an
    admin, or moved since) is never named.
    """

    return (
        StudentEnrollment.objects.current()
        .filter(school_class__in=_target_ids(item, "classes"), student__in=_target_ids(item, "excluded_students"))
        .select_related("student__user", "school_class__grade", "school_class__branch")
        .order_by("student__user__last_name", "student__user__first_name", "pk")
    )


def targets_problems(*, is_whole_school, branch_ids, grade_ids, class_ids, student_ids, excluded_ids, allowed,
                     group_ids=()):
    """
    ``{field: message}``: what a branch-scoped admin may not select. The same
    rule as ``wholly_within``, for values that aren't saved yet.
    """

    allowed = set(allowed)
    problems = {}

    if is_whole_school:
        problems["is_whole_school"] = "فقط مدیر کل می‌تواند «کل مدرسه» را انتخاب کند."
    if set(branch_ids) - allowed:
        problems["branches"] = "به همه‌ی این شعبه‌ها دسترسی ندارید."
    if grade_ids and not branch_ids:
        problems["branches"] = "پایه به‌تنهایی یعنی همه‌ی شعبه‌ها؛ شعبه را هم انتخاب کنید."
    if class_ids and SchoolClass.objects.filter(pk__in=class_ids).exclude(branch__in=allowed).exists():
        problems["classes"] = "به همه‌ی این کلاس‌ها دسترسی ندارید."
    if group_ids:
        from .models import StudentGroup

        if StudentGroup.objects.filter(pk__in=group_ids).exclude(branch__in=allowed).exists():
            problems["groups"] = "به همه‌ی این گروه‌ها دسترسی ندارید."

    def outside(ids):
        inside = StudentEnrollment.objects.current().filter(
            student__in=ids, school_class__branch__in=allowed
        ).values_list("student_id", flat=True)
        return set(ids) - set(inside)

    if outside(student_ids):
        problems["students"] = "برخی از این دانش‌آموزان در شعبه‌های شما نیستند."
    if outside(excluded_ids):
        problems["excluded_students"] = "برخی از این دانش‌آموزان در شعبه‌های شما نیستند."
    if not (is_whole_school or branch_ids or grade_ids or class_ids or student_ids or group_ids):
        problems.setdefault("branches", "حداقل یک شعبه، کلاس، گروه یا دانش‌آموز از شعبه‌های خودتان انتخاب کنید.")
    return problems
