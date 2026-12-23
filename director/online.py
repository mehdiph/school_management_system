"""
«کلاس‌های آنلاین» in the director panel (ADR-029): what is on, and for each
item how many students of each class opened the link or acknowledged the
banner. Numbers only, never a name or a link; who an item reaches and what
counts as opened come from ``online_classes``.
"""

from online_classes import audience, reports
from online_classes.models import Announcement, OnlineEvent
from online_classes.models.event import Tab

from .selectors import scope_classes

ANNOUNCEMENTS = "announcements"
TABS = [*Tab.choices, (ANNOUNCEMENTS, "اطلاعیه‌های «متوجه شدم»")]
ITEMS_PER_PAGE = 20


def clean_tab(value):
    return value if value in dict(TABS) else Tab.TODAY.value


def items(tab, filters):
    """
    The tab's active items: those reaching a class of the chosen branch and
    grade, and events of the chosen type (announcements have none).
    """

    if tab == ANNOUNCEMENTS:
        found = Announcement.objects.live().filter(requires_ack=True).order_by("-visible_from", "-pk")
    else:
        order = ("-start_at", "-pk") if tab == Tab.PAST else ("start_at", "pk")
        found = OnlineEvent.objects.visible().in_tab(tab).select_related("platform").order_by(*order)
        if filters.event_type:
            found = found.filter(event_type=filters.event_type)
    classes = _class_ids(filters)
    if classes is not None:
        found = found.filter(audience.reaches_classes(found.model, classes))
    return found


def _class_ids(filters):
    """The classes of the chosen branch and grade; ``None`` when neither is chosen: no limit."""

    if filters.branch is None and filters.grade is None:
        return None
    return [school_class.pk for school_class in scope_classes(filters.year, filters.branch, filters.grade)]


def report(about, pk, filters):
    """One active item's counts by class (of the chosen branch and grade); ``None`` if there is no such item."""

    if about == "event":
        found = OnlineEvent.objects.visible().select_related("platform")
    else:
        found = Announcement.objects.filter(is_active=True, requires_ack=True)
    item = found.filter(pk=pk).first()
    if item is None:
        return None
    tracking = reports.event_tracking(item) if about == "event" else reports.announcement_tracking(item)
    counts = audience.breakdown(item, class_ids=_class_ids(filters), tracked=tracking.rows if tracking else None)
    return {"about": about, "item": item, "tracking": tracking, "counts": counts}
