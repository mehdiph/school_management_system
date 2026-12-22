"""``/online/manage/``: the panels' pages. A namespace of its own, so the student sidebar's active item is unaffected."""

from django.urls import path

from . import manage_views as views

app_name = "online_manage"

EVENT = {"kind": "event"}

urlpatterns = [
    path("events/", views.item_list, EVENT, name="events"),
    path("events/add/", views.item_edit, EVENT, name="event_add"),
    path("events/<int:pk>/", views.item_edit, EVENT, name="event"),
]
