"""
Who may do what in the panels' online classes pages (Phase 2, Part B; ADR-029).

``PanelScope`` is the one answer to "which classes": a teacher's own classes or
a supporter's assigned ones, of the current year. It is narrower than the
user's branches and doesn't widen for a superuser. Every page starts from
``own_items`` (what the author made and may still change, D21) or
``reported_items`` (what reaches their classes, read-only, D28), so anything
else is a 404. Secrets are never read here or by any panel page (D18).
"""

from dataclasses import dataclass
from functools import wraps

from django.db.models import Exists, OuterRef, Q

from accounts.models import User
from core.selectors import current_academic_year, teacher_class_subjects
from core.services import access
from school.models import ClassSubject, SchoolClass
from staff.decorators import teacher_required
from supervisor.permissions import require_supervisor
from supervisor.selectors import SupervisorScope

from . import audience
from .models import Announcement, OnlineEvent


@dataclass(frozen=True)
class PanelScope:
    """
    The author and their classes. ``taught`` is ``{(class id, subject id)}``
    for a teacher and ``None`` for a supporter, whose reports aren't limited
    by subject.
    """

    user: object
    class_ids: frozenset
    class_subject_ids: frozenset = frozenset()
    taught: frozenset = None

    @property
    def is_teacher(self):
        return self.taught is not None

    def classes(self):
        return (
            SchoolClass.objects.filter(pk__in=self.class_ids)
            .select_related("grade", "branch")
            .order_by("branch__order", "grade__level", "section")
        )

    def class_subjects(self, keep=None):
        """The teacher's own lessons; ``keep``: one an edited event already has, so saving doesn't clear it."""

        return (
            ClassSubject.objects.filter(Q(pk__in=self.class_subject_ids) | Q(pk=keep))
            .select_related("subject", "school_class__grade", "school_class__branch")
            .order_by("school_class__branch__order", "school_class__grade__level", "school_class__section", "subject__name")
        )

    def report_class_ids(self, item):
        """
        The classes whose students this author may see in ``item``'s report
        (D28): all of theirs, except that a teacher sees an event with a
        subject only in classes where they teach that subject.
        """

        subject_id = _subject_of(item)
        if self.taught is None or subject_id is None:
            return self.class_ids
        return frozenset(class_id for class_id, taught in self.taught if taught == subject_id)


def _subject_of(item):
    """An event's subject (its class subject's, if only that is set); ``None`` for announcements."""

    if getattr(item, "subject_id", None):
        return item.subject_id
    class_subject = getattr(item, "class_subject", None)
    return class_subject.subject_id if class_subject is not None else None


def teacher_scope(user, teacher_profile):
    """Classes of the teacher's active class subjects this year, while their assignment is active (D20). One query."""

    rows = list(
        teacher_class_subjects(teacher_profile, current_academic_year())
        .filter(teacher_assignment__in=access.active_teacher_assignments())
        .values_list("pk", "school_class_id", "subject_id")
    )
    return PanelScope(
        user=user,
        class_ids=frozenset(class_id for _, class_id, _ in rows),
        class_subject_ids=frozenset(pk for pk, _, _ in rows),
        taught=frozenset((class_id, subject_id) for _, class_id, subject_id in rows),
    )


def supervisor_scope(user, supervisor):
    """The supporter's assigned classes (``SupervisorScope``), active and of the current year (D20)."""

    classes = SupervisorScope(supervisor).classes().filter(is_active=True, year__is_current=True)
    return PanelScope(user=user, class_ids=frozenset(classes.values_list("pk", flat=True)))


def panel_required(view):
    """
    For the panels' online classes pages: teachers and supporters only, each
    through their own panel's rule (anyone else goes where that rule sends
    them). The view gets ``request.panel_scope``.
    """

    @teacher_required
    def as_teacher(request, *args, **kwargs):
        request.panel_scope = teacher_scope(request.user, request.teacher_profile)
        return view(request, *args, **kwargs)

    @require_supervisor
    def as_supervisor(request, *args, **kwargs):
        request.panel_scope = supervisor_scope(request.user, request.supervisor)
        return view(request, *args, **kwargs)

    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if getattr(request.user, "role", "") == User.Roles.SUPERVISOR:
            return as_supervisor(request, *args, **kwargs)
        return as_teacher(request, *args, **kwargs)

    return wrapper


# ----------------------------------------------------------------------
# What the author made (D21)
# ----------------------------------------------------------------------

def made_by(scope, model):
    """Everything the author made in the panels; a series' occurrences belong to the admin."""

    items = model.objects.filter(created_by=scope.user)
    return items.filter(series__isnull=True) if hasattr(model, "series") else items


def own_items(scope, model):
    """
    What the author may change: made by them, for classes of theirs and nothing
    else, and (an announcement) not raised to «فوری» by an admin.
    """

    items = audience.wholly_within_classes(made_by(scope, model), scope.class_ids)
    if model is Announcement:
        items = items.exclude(level=Announcement.Level.URGENT)
    return items


def with_ownership(scope, model):
    """``made_by``, each with ``is_own``: False once it has left the author's classes (listed by title only)."""

    return made_by(scope, model).annotate(is_own=Exists(own_items(scope, model).filter(pk=OuterRef("pk"))))


# ----------------------------------------------------------------------
# What reaches the author's classes (D28)
# ----------------------------------------------------------------------

def reported_items(scope, model):
    """
    Active items that reach the author's classes, whoever made them, series
    occurrences included; for a teacher, an event with a subject only through a
    class where they teach it (``PanelScope.report_class_ids``, as one query).
    Announcements: only a supporter, and only those asking for «متوجه شدم».
    """

    items = model.objects.filter(is_active=True)
    if model is Announcement:
        if scope.is_teacher:
            return items.none()
        return items.filter(audience.reaches_classes(model, scope.class_ids), requires_ack=True)
    if not scope.is_teacher:
        return items.filter(audience.reaches_classes(model, scope.class_ids))

    rule = Q(subject__isnull=True, class_subject__isnull=True) & audience.reaches_classes(model, scope.class_ids)
    for class_ids, subject_ids in _subjects_by_classes(scope.taught).items():
        about = Q(subject__in=subject_ids) | Q(subject__isnull=True, class_subject__subject__in=subject_ids)
        rule |= about & audience.reaches_classes(model, class_ids)
    return items.filter(rule)


# ----------------------------------------------------------------------
# Recordings and «کارنامه» of a held event (Phase 3, D3)
# ----------------------------------------------------------------------

NO_SUBJECT = "این رویداد درس مشخصی ندارد؛ برای گذاشتن ضبط یا کارنامه با مدرسه تماس بگیرید."
OTHER_CLASSES = "این رویداد به کلاس‌های دیگری هم می‌رسد؛ برای گذاشتن ضبط یا کارنامه با مدرسه تماس بگیرید."


@dataclass(frozen=True)
class LinkRights:
    """What the author may do with an event's links. ``refusal``: nothing, and the sentence that says why."""

    user: object
    manages_all: bool = False
    refusal: str = ""

    def may_change(self, link):
        return not self.refusal and (self.manages_all or link.created_by_id == self.user.pk)


def link_rights(scope, event):
    """
    ``LinkRights``, or ``None`` when the event isn't theirs in any way. Whoever
    may change the event manages all its links. A teacher who only teaches its
    subject adds links and changes their own, if every class it reaches is one
    where they teach it: a link is the same for the whole audience, so nobody
    decides alone what another teacher's class sees.
    """

    if own_items(scope, OnlineEvent).filter(pk=event.pk).exists():
        return LinkRights(scope.user, manages_all=True)
    if not scope.is_teacher or not reported_items(scope, OnlineEvent).filter(pk=event.pk).exists():
        return None
    if _subject_of(event) is None:
        return LinkRights(scope.user, refusal=NO_SUBJECT)
    beyond = audience.reaches_beyond_classes(OnlineEvent, scope.report_class_ids(event))
    if OnlineEvent.objects.filter(beyond, pk=event.pk).exists():
        return LinkRights(scope.user, refusal=OTHER_CLASSES)
    return LinkRights(scope.user)


def _subjects_by_classes(taught):
    """``{classes: subjects}``: subjects taught in the same classes share one condition of the query."""

    classes_of = {}
    for class_id, subject_id in taught:
        classes_of.setdefault(subject_id, set()).add(class_id)
    grouped = {}
    for subject_id, class_ids in classes_of.items():
        grouped.setdefault(frozenset(class_ids), []).append(subject_id)
    return grouped
