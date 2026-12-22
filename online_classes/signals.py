"""
Uploaded images are removed once nothing points at them, with the website
app's handlers (``website.signals``): when an image is replaced or cleared,
and when its row is deleted. Files go after commit.

Occurrences of weekly series follow the school calendar's closures through
``academic_calendar.signals.closures_synced`` (Phase 2, D4): the calendar
sends it from its own sync, and never imports this app.
"""

from django.db.models.signals import post_delete, pre_save

from academic_calendar.signals import closures_synced
from website.signals import delete_files_of_deleted_row, delete_replaced_files

from .models import Announcement, OnlinePlatform

MODELS_WITH_IMAGES = (OnlinePlatform, Announcement)


def _closures_changed(sender, start, end, academic_year=None, **kwargs):
    from .series import sync_closures

    sync_closures(start, end, academic_year=academic_year)


def connect():
    for model in MODELS_WITH_IMAGES:
        pre_save.connect(delete_replaced_files, sender=model, dispatch_uid=f"online-replace-{model.__name__}")
        post_delete.connect(delete_files_of_deleted_row, sender=model, dispatch_uid=f"online-delete-{model.__name__}")
    closures_synced.connect(_closures_changed, dispatch_uid="online-series-closures")
