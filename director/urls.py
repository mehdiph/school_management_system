from django.urls import path

from . import views

app_name = "director"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("execution/", views.execution, name="execution"),
    path("attendance/", views.attendance, name="attendance"),
    path("online/", views.online, name="online"),
    path("online/event/<int:pk>/", views.online_report, {"about": "event"}, name="online_event"),
    path("online/announcement/<int:pk>/", views.online_report, {"about": "announcement"}, name="online_announcement"),
]
