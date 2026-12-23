from django.contrib import messages
from django.http import Http404, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from student.decorators import student_required
from student.selectors import current_enrollment

from . import selectors, services
from .models.event import Tab


@student_required
@never_cache
def online_page(request):
    """«کلاس‌ها و آزمون‌های آنلاین»: personal links and credentials, so never cached."""

    tab = request.GET.get("tab", Tab.TODAY)
    if tab not in Tab.values:
        raise Http404
    profile = request.user.student_profile
    context = selectors.online_page(profile, tab)
    # Shown now, so seen: the marks go on the next load (D10). The dashboard never clears them.
    services.mark_seen(context["cards"], profile.pk)
    template = "online_classes/_page_list.html" if request.GET.get("partial") == "1" else "online_classes/online_page.html"
    return render(request, template, context)


@student_required
@never_cache
def join(request, pk):
    """
    «ورود» (D13): records the open and redirects to the link, which never
    appears in our pages, URLs or logs. Outside the audience is a 404; in it
    but not now, back to the student's page with why. ``?test=1``
    («آزمایش ورود») follows the credentials window and is not counted.
    """

    test = request.GET.get("test") == "1"
    profile = request.user.student_profile
    target = selectors.join_target(profile, pk, test=test)
    if target.refusal:
        messages.info(request, target.refusal)
        response = redirect("online_classes:online")
    else:
        if not test:
            services.record_open(target.card.event, profile)
        response = HttpResponseRedirect(target.url)
    return _untraceable(response)


def _untraceable(response):
    """An outside address is never cached, and the outside site isn't told where the student came from."""

    response["Cache-Control"] = "no-store"
    response["Referrer-Policy"] = "no-referrer"
    return response


@student_required
@never_cache
def archive(request):
    """«آرشیو» (Phase 3, D5): the year's ended events with their recordings and «کارنامه»."""

    return render(request, "online_classes/archive.html", selectors.archive_page(request.user.student_profile, request.GET))


@student_required
@never_cache
def calendar(request):
    """«تقویم» (Phase 3, D11): a month of titles, times and statuses. Only the student page clears the marks."""

    context = selectors.calendar_page(request.user.student_profile, request.GET.get("month", ""))
    return render(request, "online_classes/calendar.html", context)


@student_required
@never_cache
def open_link(request, pk):
    """
    A recording or «کارنامه» (Phase 3, §1): the same 404 as ``join`` for anything
    the student may not see; an expired recording goes back with the reason.
    Opening one isn't recorded (D6).
    """

    target = selectors.link_target(request.user.student_profile, pk)
    if target.refusal:
        messages.info(request, target.refusal)
        return _untraceable(redirect("online_classes:archive"))
    return _untraceable(HttpResponseRedirect(target.url))


@student_required
@require_POST
def acknowledge_announcement(request, pk):
    """«متوجه شدم» (D15): a plain form. Outside the audience or display window is a 404."""

    profile = request.user.student_profile
    announcement = get_object_or_404(selectors.live_announcements(current_enrollment(profile)), pk=pk)
    if not announcement.requires_ack:
        raise Http404
    services.acknowledge(announcement, profile)
    if request.GET.get("partial") == "1":
        return HttpResponse(status=204)
    return redirect("student:dashboard")


@student_required
@require_POST
def dismiss_announcement(request, pk):
    """
    A plain form, so it works without JS. Outside the student's audience or
    display window is a 404; a banner that may not be closed is a 403.
    """

    profile = request.user.student_profile
    announcement = get_object_or_404(selectors.live_announcements(current_enrollment(profile)), pk=pk)
    if not announcement.can_be_dismissed:
        return HttpResponse(status=403)
    if announcement.requires_ack and not announcement.acks.filter(student=profile).exists():
        return HttpResponse(status=403)  # «متوجه شدم» first (D15)
    services.dismiss(announcement, profile)
    if request.GET.get("partial") == "1":
        return HttpResponse(status=204)
    return redirect("student:dashboard")
