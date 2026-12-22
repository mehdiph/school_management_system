"""
Makes the occurrences of weekly online classes match their series and the
school calendar's closures (Phase 2, D5).

Every save of a series and every closure change already syncs on its own;
this command is for repairs (e.g. after data was changed directly in the
database) and for checking what a sync would do.

    python manage.py sync_online_series                 # every series
    python manage.py sync_online_series --series 7      # one series
    python manage.py sync_online_series --dry-run       # report, roll back

It runs ``online_classes.series.sync_series``, the same code the admin uses,
and is idempotent: a second run reports no changes. Started occurrences are
never changed.
"""

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from online_classes.models import OnlineSeries
from online_classes.series import SyncReport, sync_series


class _DryRun(Exception):
    pass


class Command(BaseCommand):
    help = "Creates, updates and cancels the occurrences of weekly online classes to match their series and closures."

    def add_arguments(self, parser):
        parser.add_argument("--series", type=int, help="OnlineSeries id (default: every series).")
        parser.add_argument("--dry-run", action="store_true", help="Report what would change, then roll everything back.")

    def handle(self, *args, **options):
        series = OnlineSeries.objects.order_by("pk")
        if options["series"] is not None:
            series = series.filter(pk=options["series"])
            if not series.exists():
                raise CommandError(f"No series with id {options['series']}.")

        report = SyncReport()
        try:
            with transaction.atomic():
                for item in series:
                    report += sync_series(item)
                if options["dry_run"]:
                    raise _DryRun
        except _DryRun:
            self.stdout.write(self.style.WARNING("Dry run: nothing was saved."))

        self.stdout.write(
            f"created={report.created} updated={report.updated} deactivated={report.deactivated} "
            f"cancelled={report.cancelled} restored={report.restored} "
            f"partial_closures={len(report.partial)} detached_dropped={len(report.detached_dropped)}"
        )
        for note in report.partial:
            self.stdout.write(f"  partial closure: {note.day:%Y-%m-%d} {note.closure} ({note.closure.event_type})")
        for event in report.detached_dropped:
            self.stdout.write(f"  detached occurrence kept: id={event.pk} {event.occurrence_date}")
        if not options["dry_run"]:
            self.stdout.write(self.style.SUCCESS("Done."))
