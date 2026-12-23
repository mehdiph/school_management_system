"""``/online/manage/``: the panels' pages. A namespace of its own, so the student sidebar's active item is unaffected."""

from django.urls import path

from . import manage_views as views

app_name = "online_manage"

EVENT = {"kind": "event"}
ANNOUNCEMENT = {"kind": "announcement"}

urlpatterns = [
    path("events/", views.item_list, EVENT, name="events"),
    path("events/add/", views.item_edit, EVENT, name="event_add"),
    path("events/<int:pk>/", views.item_edit, EVENT, name="event"),
    path("events/<int:pk>/students/", views.students, EVENT, name="event_students"),
    path("events/<int:pk>/students/exclude/", views.exclude, EVENT, name="event_exclude"),
    path("events/<int:pk>/access/add/", views.access_edit, name="event_access_add"),
    path("events/<int:pk>/access/<int:row_pk>/", views.access_edit, name="event_access"),
    path("events/<int:pk>/access/template/", views.access_template, name="event_access_template"),
    path("events/<int:pk>/access/import/", views.access_import, name="event_access_import"),
    path("events/<int:pk>/links/", views.links, name="event_links"),
    path("events/<int:pk>/links/<int:link_pk>/", views.links, name="event_link"),
    path("events/<int:pk>/links/<int:link_pk>/delete/", views.delete_link, name="event_link_delete"),
    path("announcements/", views.item_list, ANNOUNCEMENT, name="announcements"),
    path("announcements/add/", views.item_edit, ANNOUNCEMENT, name="announcement_add"),
    path("announcements/<int:pk>/", views.item_edit, ANNOUNCEMENT, name="announcement"),
    path("announcements/<int:pk>/students/", views.students, ANNOUNCEMENT, name="announcement_students"),
    path("announcements/<int:pk>/students/exclude/", views.exclude, ANNOUNCEMENT, name="announcement_exclude"),
    path("reports/", views.report_list, name="reports"),
    path("reports/event/<int:pk>/", views.report, {"about": "event"}, name="report_event"),
    path("reports/announcement/<int:pk>/", views.report, {"about": "announcement"}, name="report_announcement"),
]
