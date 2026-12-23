"""
«کلاس‌های آنلاین» in the teacher's and the supporter's panel (Phase 2, Part B,
D16): the author's own items, inside each panel's shell. Every page starts from
``permissions.own_items``, so anyone else's item, and one that has left the
author's classes, is a 404. Forms, services and the student list are the
admin's (``forms``, ``services``, ``reports``); secrets are never read here.
"""

from dataclasses import dataclass
from functools import wraps

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from . import audience, changes, importer, permissions, reports, services
from .import_template import build_template
from .manage_forms import AccessForm, AnnouncementForm, EventForm, LinkForm
from .models import Announcement, OnlineEvent, OnlineEventAccess, OnlineEventLink
from .models.event import Tab
from .models.link import SHARED_LINK_WARNING

ITEMS_PER_PAGE = 20
#: A longer posted id can't be a row's, and SQLite refuses to compare it.
MAX_ID_DIGITS = 18

#: Each shell's own class names, so one set of templates looks like the panel it is in.
UI = {
    "teacher": {
        "shell": "online_classes/manage/_teacher.html", "card": "ui-card om-card", "title": "ui-card__title",
        "btn": "ui-btn ui-btn--secondary", "primary": "ui-btn ui-btn--primary", "small": "ui-btn ui-btn--secondary ui-btn--sm",
        "link": "ui-link", "muted": "ui-help", "field": "ui-field", "label": "ui-label", "input": "ui-input",
        "error": "ui-error", "tabs": "ui-tabs", "tab": "ui-tab", "current": "", "badge": "ui-badge ui-badge--neutral",
        "badge_ok": "ui-badge ui-badge--success", "badge_warn": "ui-badge ui-badge--warning",
        "note": "ui-alert ui-alert--info", "warning": "ui-alert ui-alert--warning", "empty": "ui-empty",
        "table": "om-table",
    },
    "panel": {
        "shell": "online_classes/manage/_panel.html", "card": "sv-card om-card", "title": "",
        "btn": "btn btn--outline", "primary": "btn btn--primary", "small": "btn btn--outline btn--small",
        "link": "link-action", "muted": "sv-footnote", "field": "sv-field", "label": "", "input": "",
        "error": "errorlist", "tabs": "status-pills", "tab": "status-pill", "current": "is-active",
        "badge": "badge badge--gray", "badge_ok": "badge badge--success", "badge_warn": "badge badge--warning",
        "note": "om-note", "warning": "om-note om-note--warning", "empty": "empty-state", "table": "sv-table om-table",
    },
}


@dataclass(frozen=True)
class Kind:
    """What a page is about: an event or an announcement, with its texts."""

    key: str
    model: type
    form: type
    noun: str
    plural: str
    new: str
    ordering: tuple

    def url(self, name, *args):
        return reverse(f"online_manage:{self.key}{name}", args=args)


KINDS = {
    "event": Kind("event", OnlineEvent, EventForm, "رویداد", "کلاس‌ها و آزمون‌های من", "کلاس یا آزمون تازه", ("-start_at", "-pk")),
    "announcement": Kind(
        "announcement", Announcement, AnnouncementForm, "اطلاعیه", "اطلاعیه‌های من", "اطلاعیه‌ی تازه", ("-visible_from", "-pk"),
    ),
}


def panel_page(view):
    """
    Teachers and supporters only, never cached; ``kind`` becomes a ``Kind``.
    Announcements are a supporter's (D25): a 404 for a teacher.
    """

    @never_cache
    @permissions.panel_required
    @wraps(view)
    def wrapper(request, *args, kind=None, **kwargs):
        if kind == "announcement" and request.panel_scope.is_teacher:
            raise Http404
        if kind is not None:
            kwargs["kind"] = KINDS[kind]
        return view(request, *args, **kwargs)

    return wrapper


def _ui(request):
    return UI["teacher" if request.panel_scope.is_teacher else "panel"]


def _render(request, name, context):
    return render(request, f"online_classes/manage/{name}.html", {
        "ui": _ui(request), "scope": request.panel_scope, "now": timezone.now(), **context,
    })


def _own(request, kind, pk):
    """The author's own item, still inside their classes; anything else is a 404 (D21)."""

    return get_object_or_404(permissions.own_items(request.panel_scope, kind.model), pk=pk)


@panel_page
def item_list(request, kind):
    items = (
        permissions.with_ownership(request.panel_scope, kind.model)
        .prefetch_related("classes__grade", "classes__branch")
        .order_by(*kind.ordering)
    )
    return _render(request, f"{kind.key}_list", {
        "kind": kind,
        "section": kind.key,
        "page": Paginator(items, ITEMS_PER_PAGE).get_page(request.GET.get("page")),
        "has_classes": bool(request.panel_scope.class_ids),
        "add_url": kind.url("_add"),
    })


@panel_page
def item_edit(request, kind, pk=None):
    item = _own(request, kind, pk) if pk is not None else None
    if item is None and not request.panel_scope.class_ids:
        raise Http404
    form = kind.form(
        request.POST or None, instance=item, scope=request.panel_scope, input_class=_ui(request)["input"],
    )
    if request.method == "POST" and form.is_valid():
        saved = _save(kind, form, request.user)
        messages.success(request, "ثبت شد." if item is None else "تغییرات ذخیره شد.")
        return redirect(kind.url("", saved.pk))
    return _render(request, "edit", {
        "kind": kind, "section": kind.key, "form": form, "item": item, "list_url": kind.url("s"),
        "students_url": kind.url("_students", item.pk) if item else "",
        "links_url": kind.url("_links", item.pk) if _takes_links(item) else "",
    })


@transaction.atomic
def _save(kind, form, user):
    item = form.save(commit=False)
    if kind.model is OnlineEvent:
        services.save_event(item, user)  # and the change log, so families see «تغییر کرد»
    else:
        services.save_item(item, user)
    form.save_m2m()
    return item


# ----------------------------------------------------------------------
# The student list and its report (D23, D24, D26)
# ----------------------------------------------------------------------

def _personal(item):
    """The item as a personal event, whose access rows are listed; ``None`` for anything else."""

    is_personal = getattr(item, "access_mode", None) == OnlineEvent.AccessMode.PERSONAL
    return item if is_personal else None


def _tracking(item):
    return reports.event_tracking(item) if isinstance(item, OnlineEvent) else reports.announcement_tracking(item)


@panel_page
@require_GET
def students(request, kind, pk):
    """Who receives the author's item, who opened it, and whom they have left out."""

    item = _own(request, kind, pk)
    listed = reports.StudentList(
        item, request.GET, event=_personal(item), tracking=_tracking(item),
        class_ids=request.panel_scope.class_ids, national_code=False,
    )
    if listed.tracking and request.GET.get("export") == "xlsx":
        return listed.export()
    query = f"?{request.GET.urlencode()}" if request.GET else ""
    links = {}
    if _personal(item):
        links = {
            "row_url": lambda row: kind.url("_access", item.pk, row.pk),
            "add_url": lambda enrollment: f"{kind.url('_access_add', item.pk)}?student={enrollment.student_id}",
        }
    return _render(request, "students", {
        **listed.context(**links),
        "import_url": kind.url("_access_import", item.pk) if links else "",
        "kind": kind,
        "section": kind.key,
        "back_url": kind.url("", item.pk),
        "exclude_url": kind.url("_exclude", item.pk) + query,
        "excluded": audience.excluded_in_classes(item),
    })


@panel_page
@require_POST
def exclude(request, kind, pk):
    """«نشان نده» and «برگرداندن» (D24); a student who isn't on that list is a 404, named nowhere."""

    item = _own(request, kind, pk)
    change = {"exclude": services.exclude_student, "restore": services.restore_student}.get(request.POST.get("action"))
    student = request.POST.get("student", "")
    if change is None or not student.isdecimal() or len(student) > MAX_ID_DIGITS or not change(item, int(student)):
        raise Http404
    messages.success(request, "تغییر مخاطبان ذخیره شد.")
    return redirect(f"{kind.url('_students', item.pk)}?{request.GET.urlencode()}")


# ----------------------------------------------------------------------
# Personal access rows (D22): written here, never read back (D18)
# ----------------------------------------------------------------------

def _own_personal(request, pk):
    items = permissions.own_items(request.panel_scope, OnlineEvent).filter(access_mode=OnlineEvent.AccessMode.PERSONAL)
    return get_object_or_404(items.select_related("platform"), pk=pk)


@panel_page
def access_edit(request, pk, row_pk=None):
    """
    A student's row, reached only through the author's own event and only while
    the student is in its audience. What is stored is never shown: a blank
    field keeps it.
    """

    event = _own_personal(request, pk)
    row = None
    if row_pk is not None:
        rows = OnlineEventAccess.objects.of(event).select_related("student__user")
        reached = audience.reached_enrollments(event).order_by().values("student")
        row = get_object_or_404(rows.filter(student__in=reached), pk=row_pk)
    form = AccessForm(
        request.POST or None, instance=row, event=event, request=request, input_class=_ui(request)["input"],
        initial={"student": request.GET.get("student", "")} if row is None else None,
    )
    students_url = KINDS["event"].url("_students", event.pk)
    if request.method == "POST" and form.is_valid():
        way_in = form.changes_way_in
        with transaction.atomic():
            saved = form.save()
            if way_in:
                changes.record_access(saved, user=request.user)
        messages.success(request, "اطلاعات ورود ذخیره شد.")
        return redirect(students_url)
    return _render(request, "access_form", {
        "section": "event", "form": form, "row": row, "item": event, "back_url": students_url,
    })


@panel_page
@require_GET
def access_template(request, pk):
    event = _own_personal(request, pk)
    return reports.xlsx_response(build_template(event, national_codes=False), f"online-access-{event.pk}.xlsx")


@panel_page
def access_import(request, pk):
    event = _own_personal(request, pk)
    step = importer.handle(request, event, audience_only=True)
    if step.saved:
        messages.success(request, importer.saved_message(*step.saved))
        return redirect(KINDS["event"].url("_students", event.pk))
    return _render(request, "access_import", {
        **step.context(),
        "section": "event",
        "item": event,
        "back_url": KINDS["event"].url("_students", event.pk),
        "import_url": KINDS["event"].url("_access_import", event.pk),
        "template_url": KINDS["event"].url("_access_template", event.pk),
    })


# ----------------------------------------------------------------------
# Recordings and «کارنامه» of a held event (Phase 3, D3)
# ----------------------------------------------------------------------

def _takes_links(item):
    return isinstance(item, OnlineEvent) and item.takes_links_at(timezone.now())


def _event_for_links(request, pk):
    """``(event, rights)`` of a held event whose links this author may manage; anything else is a 404."""

    event = get_object_or_404(OnlineEvent, pk=pk)
    rights = permissions.link_rights(request.panel_scope, event) if _takes_links(event) else None
    if rights is None or rights.refusal:
        raise Http404
    return event, rights


def _changeable_link(event, rights, link_pk):
    link = get_object_or_404(event.links, pk=link_pk)
    if not rights.may_change(link):
        raise Http404
    return link


@panel_page
def links(request, pk, link_pk=None):
    """The event's links and a form: adding one, or changing ``link_pk``. Others' links are listed by title only."""

    event, rights = _event_for_links(request, pk)
    link = _changeable_link(event, rights, link_pk) if link_pk is not None else None
    form = LinkForm(
        request.POST or None, instance=link or OnlineEventLink(event=event), input_class=_ui(request)["input"],
    )
    if request.method == "POST" and form.is_valid():
        try:
            services.save_link(form.save(commit=False), request.user)
        except ValidationError as error:
            form.add_error(None, error)
        else:
            messages.success(request, "ثبت شد." if link is None else "تغییرات ذخیره شد.")
            return redirect("online_manage:event_links", event.pk)
    kind = KINDS["event"]
    back_url = kind.url("", event.pk) if rights.manages_all else (
        reverse("online_manage:report_event", args=[event.pk]) + f"?tab={Tab.PAST}"
    )
    return _render(request, "links", {
        "section": "event" if rights.manages_all else "reports",
        "item": event,
        "form": form,
        "link": link,
        "links": [(row, rights.may_change(row)) for row in event.links.select_related("created_by")],
        "warning": SHARED_LINK_WARNING,
        "back_url": back_url,
    })


@panel_page
@require_POST
def delete_link(request, pk, link_pk):
    event, rights = _event_for_links(request, pk)
    _changeable_link(event, rights, link_pk).delete()
    messages.success(request, "لینک حذف شد.")
    return redirect("online_manage:event_links", event.pk)


# ----------------------------------------------------------------------
# «گزارش کلاس‌های من» (D28): read-only, whoever made the item
# ----------------------------------------------------------------------

REPORTED = {"event": OnlineEvent, "announcement": Announcement}


def _clean_tab(request):
    tab = request.GET.get("tab")
    return tab if tab in Tab.values else Tab.TODAY.value


@panel_page
@require_GET
def report_list(request):
    """
    Every item that reaches the author's classes: events on the student page's
    tabs (``in_tab``), nearest first; announcements only for a supporter.
    """

    scope = request.panel_scope
    about = "announcement" if request.GET.get("about") == "announcement" and not scope.is_teacher else "event"
    items = permissions.reported_items(scope, REPORTED[about])
    if about == "event":
        tab = _clean_tab(request)
        order = ("-start_at", "-pk") if tab == Tab.PAST else ("start_at", "pk")
        items = items.in_tab(tab).select_related("subject", "class_subject__subject").order_by(*order)
    else:
        tab = ""
        items = items.order_by("-visible_from", "-pk")
    return _render(request, "report_list", {
        "section": "reports", "about": about, "tab": tab, "tabs": Tab.choices,
        "page": Paginator(items, ITEMS_PER_PAGE).get_page(request.GET.get("page")),
    })


@panel_page
@require_GET
def report(request, about, pk):
    """
    One item's report on the author's own classes: counts, names and Excel,
    nothing else. No access rows, not even how many are missing: those belong
    to whoever made the item. No time limit: ``?tab=`` is only the list's tab,
    kept for the way back.
    """

    scope = request.panel_scope
    item = get_object_or_404(permissions.reported_items(scope, REPORTED[about]), pk=pk)
    listed = reports.StudentList(
        item, request.GET, tracking=_tracking(item), class_ids=scope.report_class_ids(item), national_code=False,
        keep={"tab": _clean_tab(request)} if about == "event" else None,
    )
    if listed.tracking and request.GET.get("export") == "xlsx":
        return listed.export()
    rights = permissions.link_rights(scope, item) if _takes_links(item) else None
    return _render(request, "report", {
        **listed.context(), "section": "reports", "about": about,
        "links_url": KINDS["event"].url("_links", item.pk) if rights and not rights.refusal else "",
        "links_refusal": rights.refusal if rights else "",
    })
