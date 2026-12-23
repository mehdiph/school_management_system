"""
Empties personal access data some time after its event has ended (Phase 3,
D8–D10): links, usernames, passwords, codes and notes. The rows stay, marked
as cleared; opens and the change log are not touched.

    python manage.py clear_online_access            # dry run: reports only
    python manage.py clear_online_access --apply    # clears

``ONLINE_ACCESS_RETENTION_DAYS`` says how long the data is kept. A weekly
series' own rows wait for its last session; a session's own rows follow that
session. An active postponed event hasn't ended: it is listed, so a forgotten
one is noticed. It prints ids, dates and counts, never a name or a value.
Running it again clears nothing more. Database backups made earlier still hold
the old data (``docs/apps/online_classes.md``).
"""

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db.models import Count, Q
from django.utils import timezone

from core.moments import to_utc
from online_classes import services
from online_classes.models import OnlineEvent, OnlineSeries
from online_classes.series import has_ended

LIVE_ROWS = Count("access_rows", filter=Q(access_rows__cleared_at__isnull=True))
POSTPONED = Q(status=OnlineEvent.Status.POSTPONED, is_active=True)


def _day(moment):
    return f"{timezone.localtime(moment):%Y-%m-%d}"


class Command(BaseCommand):
    help = "Empties the personal access rows of online events that ended long enough ago (dry run unless --apply)."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="clear the rows; without it, only report")

    def handle(self, *args, **options):
        apply = options["apply"]
        cutoff = services.retention_cutoff()
        self.stdout.write(f"Retention: {settings.ONLINE_ACCESS_RETENTION_DAYS} days; ended on or before {_day(cutoff)}.")

        events = OnlineEvent.objects.annotate(live=LIVE_ROWS).filter(live__gt=0, end_at__lte=to_utc(cutoff)).order_by("pk")
        series = [
            item for item in OnlineSeries.objects.annotate(live=LIVE_ROWS).filter(live__gt=0).order_by("pk")
            if has_ended(item, cutoff)
        ]
        owners = [("event", event, event.end) for event in events if event.has_ended_at(cutoff)]
        owners += [("series", item, self._series_end(item)) for item in series]

        totals = {"event": [0, 0], "series": [0, 0]}
        for kind, owner, end in owners:
            rows = services.clear_access(owner, cutoff) if apply else owner.live
            totals[kind][0] += 1
            totals[kind][1] += rows
            self.stdout.write(f"  {kind}={owner.pk} ended={_day(end)} rows={rows}")
        self._list_postponed(cutoff)

        verb = "cleared" if apply else "would be cleared"
        self.stdout.write(
            f"events={totals['event'][0]} series={totals['series'][0]} "
            f"rows {verb}={totals['event'][1] + totals['series'][1]}"
        )
        if apply:
            self.stdout.write(self.style.SUCCESS("Done."))
        else:
            self.stdout.write("Dry run: nothing was written. Run again with --apply.")

    @staticmethod
    def _series_end(series):
        last = series.occurrences.order_by("-end_at").first()
        return last.end if last else series.moments_on(series.end_date.togregorian())[1]

    def _list_postponed(self, cutoff):
        """Postponed events past their old time that keep rows waiting, their own or their series'."""

        waiting = (
            OnlineEvent.objects.annotate(live=LIVE_ROWS)
            .filter(POSTPONED, end_at__lte=to_utc(cutoff))
            .filter(Q(live__gt=0) | Q(series__in=OnlineSeries.objects.annotate(live=LIVE_ROWS).filter(live__gt=0)))
            .order_by("pk")
        )
        for event in waiting:
            of_series = f" series={event.series_id}" if event.series_id else ""
            self.stdout.write(self.style.WARNING(
                f"  not cleared, postponed with no new date: event={event.pk}{of_series} rows={event.live}"
            ))
