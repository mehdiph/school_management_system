"""
The director panel: the school's daily attendance at a glance, read-only.

Every page is a GET view whose state is in the query string (branch, and
on the attendance page the period), so any view can be bookmarked or sent
as a link and works without JavaScript. The page data comes from
``director.selectors`` in one call; the views only read the request and
render.
"""

from urllib.parse import urlencode

from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone

from . import online as online_pages
from . import selectors
from .forms import PERIOD_CHOICES, DirectorFilterForm, OnlineFilterForm
from .permissions import director_required


def _setup(request, page, online=False):
    """
    ``(context, filters, dims, as_of)``: the filter bar and what every
    page shows around it. ``filters`` is None when there is no current
    academic year (the page then only says so). ``online``: the online
    pages' filters, with a grade and an event type.
    """

    dims = selectors.Dimensions.load()
    as_of = timezone.localtime()
    context = {"page": page, "dims": dims, "today": as_of.date()}
    if dims.year is None:
        return context, None, dims, as_of

    choices = {"year": dims.year, "branches": dims.branches, "today": as_of.date()}
    if online:
        form = OnlineFilterForm(request.GET, grades=selectors.scope_grades(dims.year), **choices)
    else:
        form = DirectorFilterForm(request.GET, **choices)
    filters = form.filters()
    context.update({
        "form": form,
        "filters": filters,
        # The sidebar's links keep the branch only: each page has its own period.
        "director_query": filters.query(period=None, grade=None, type=None),
        "period_choices": PERIOD_CHOICES,
        "year": dims.year,
    })
    return context, filters, dims, as_of


@director_required
def dashboard(request):
    context, filters, dims, as_of = _setup(request, "dashboard")
    if filters is not None:
        context.update(selectors.home(dims, filters, as_of))
    return render(request, "director/home.html", context)


@director_required
def attendance(request):
    context, filters, dims, as_of = _setup(request, "attendance")
    if filters is not None:
        context.update(selectors.attendance_page(dims, filters, as_of))
    return render(request, "director/attendance.html", context)


@director_required
def online(request):
    """Online classes, exams and the announcements asking for «متوجه شدم»: titles and times, each with a report."""

    context, filters, dims, _ = _setup(request, "online", online=True)
    if filters is not None:
        tab = online_pages.clean_tab(request.GET.get("tab"))
        page_obj = Paginator(online_pages.items(tab, filters), online_pages.ITEMS_PER_PAGE).get_page(request.GET.get("page"))
        context.update({
            "tab": tab,
            "tabs": online_pages.TABS,
            "is_announcements": tab == online_pages.ANNOUNCEMENTS,
            "page_obj": page_obj,
            # A report's link carries the list's place, so the report can lead back to it.
            "list_query": filters.query(tab=tab, page=page_obj.number if page_obj.number > 1 else None),
        })
    return render(request, "director/online.html", context)


@director_required
def online_report(request, about, pk):
    """One item's numbers by class: no student's name, no join link, no export (ADR-029)."""

    context, filters, _, _ = _setup(request, "online_report", online=True)
    if filters is not None:
        report = online_pages.report(about, pk, filters)
        if report is None:
            raise Http404
        tab = online_pages.ANNOUNCEMENTS if about == "announcement" else online_pages.clean_tab(request.GET.get("tab"))
        page = request.GET.get("page", "")
        context.update(report)
        context.update({"tab": tab, "list_query": filters.query(tab=tab, page=page if page.isdecimal() else None)})
    return render(request, "director/online_report.html", context)


@director_required
def execution(request):
    """
    Program execution is deferred until curriculum budgeting («بودجه‌بندی»)
    exists (ADR-023): old links and bookmarks land on the home page, with
    their branch. A temporary redirect, since the page is to come back.
    """

    url = reverse("director:dashboard")
    branch = request.GET.get("branch", "")
    return redirect(f"{url}?{urlencode({'branch': branch})}" if branch.isdigit() else url)
