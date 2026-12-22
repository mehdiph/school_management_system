"""``/online/manage/``: the panels' pages. A namespace of its own, so the student sidebar's active item is unaffected."""

from django.urls import path

from . import manage_views as views

app_name = "online_manage"

EVENT = {"kind": "event"}

urlpatterns = [
    path("events/", views.item_list, EVENT, name="events"),
    path("events/add/", views.item_edit, EVENT, name="event_add"),
    path("events/<int:pk>/", views.item_edit, EVENT, name="event"),
    path("events/<int:pk>/students/", views.students, EVENT, name="event_students"),
    path("events/<int:pk>/students/exclude/", views.exclude, EVENT, name="event_exclude"),
    path("reports/", views.report_list, name="reports"),
    path("reports/event/<int:pk>/", views.report, {"about": "event"}, name="report_event"),
    path("reports/announcement/<int:pk>/", views.report, {"about": "announcement"}, name="report_announcement"),
]
