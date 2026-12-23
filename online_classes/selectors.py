"""
What a student sees: everything is read here, once per page, whatever the
number of events, audiences and access rows. Time-based state comes from the
clock, never from a job (D9). A link or a credential enters a card only while
it may be shown, so it can't reach a template too early (D11, D12).
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import jdatetime
from django.conf import settings
from django.core.paginator import Paginator
from django.db.models import Exists, OuterRef, Q
from django.http import Http404
from django.utils import timezone
from django.utils.http import urlencode

from academic_calendar.services import Closures, date_range, to_jalali
from core.moments import as_datetime, to_utc
from core.templatetags.jalali_tags import WEEKDAYS, fa_digits, format_jalali
from school.colors import is_hex_color, safe_hex
from school.models import Subject
from student.selectors import current_enrollment

from . import audience, changes, crypto
from .models import Announcement, OnlineEvent, OnlineEventAccess, OnlineEventLink
from .models.event import Tab
from .validators import safe_https_url

logger = logging.getLogger(__name__)


def countdown_text(seconds):
    """«۳ روز و ۲ ساعت دیگر»; ``static/online_classes/js/online.js`` writes the same while it ticks."""

    seconds = max(int(seconds), 0)
    days, rest = divmod(seconds, 86400)
    hours, rest = divmod(rest, 3600)
    minutes, secs = divmod(rest, 60)
    if days:
        parts = [f"{days} روز"] + ([f"{hours} ساعت"] if hours else [])
    elif hours:
        parts = [f"{hours} ساعت"] + ([f"{minutes} دقیقه"] if minutes else [])
    elif minutes:
        parts = [f"{minutes} دقیقه"] + ([f"{secs} ثانیه"] if secs else [])
    else:
        parts = [f"{secs} ثانیه"]
    return fa_digits(" و ".join(parts) + " دیگر")


def moment_text(moment):
    """«سه‌شنبه ۱۲ آذر ۱۴۰۵، ساعت ۱۰:۰۰» in Tehran time."""

    local = timezone.localtime(moment)
    return f"{format_jalali(local.date(), with_weekday=True)}، ساعت {fa_digits(local.strftime('%H:%M'))}"


def time_text(moment):
    return fa_digits(timezone.localtime(moment).strftime("%H:%M"))


@dataclass
class EventCard:
    event: OnlineEvent
    now: object
    join_url: str = ""
    test_url: str = ""
    username: str = ""
    password: str = ""
    access_code: str = ""
    note: str = ""
    has_row: bool = False
    has_personal_link: bool = False
    credentials_failed: bool = False
    #: «جدید», or what «تغییر کرد» since the student last saw it (Phase 2, D10); never on an ended card.
    is_new: bool = False
    changed: list = field(default_factory=list)
    #: Recordings and «کارنامه» of a held event, expired ones left out (Phase 3, §1).
    links: list = field(default_factory=list)

    @property
    def state(self):
        return self.event.state_at(self.now)

    @property
    def is_marked(self):
        return self.is_new or bool(self.changed)

    @property
    def changed_text(self):
        return "، ".join(self.changed)

    @property
    def is_live(self):
        return self.event.is_scheduled and self.state == OnlineEvent.State.LIVE

    @property
    def is_past(self):
        return not self.event.is_postponed and self.state == OnlineEvent.State.ENDED

    @property
    def status_label(self):
        if self.event.is_cancelled:
            return "لغو شد"
        if self.event.is_postponed:
            return "به تعویق افتاد"
        if self.is_live:
            return "در حال برگزاری"
        if self.is_past:
            return "پایان یافت"
        return "به‌زودی"

    @property
    def status_kind(self):
        if self.event.is_cancelled:
            return "cancelled"
        if self.event.is_postponed:
            return "postponed"
        if self.is_live:
            return "live"
        return "ended" if self.is_past else "upcoming"

    @property
    def is_personal(self):
        return self.event.access_mode == OnlineEvent.AccessMode.PERSONAL

    @property
    def is_info_only(self):
        return self.event.access_mode == OnlineEvent.AccessMode.INFO

    @property
    def can_join(self):
        return self.event.can_join_at(self.now) and bool(self.join_url)

    @property
    def is_waiting_to_join(self):
        """Scheduled, has or will have a way in, and the join window hasn't opened yet."""

        has_link = self.has_personal_link or bool(self.event.join_url)
        return (
            self.event.is_scheduled
            and not self.is_info_only
            and has_link
            and self.now < self.event.join_opens_at
            and not self.missing_row
        )

    @property
    def missing_row(self):
        """«لینک شما هنوز ثبت نشده»: shown at all times, so a family can act before the exam."""

        return self.is_personal and not self.has_row and self.event.is_scheduled and self.now < self.event.end

    @property
    def credentials_open(self):
        return self.has_row and self.event.credentials_open_on(self.now) and not self.credentials_failed

    @property
    def has_credentials(self):
        return self.credentials_open and bool(self.username or self.password or self.access_code)

    @property
    def row_waiting(self):
        """A row exists; its details open later."""

        return self.has_row and self.event.is_scheduled and self.now < self.event.credentials_open_at

    @property
    def starts_text(self):
        return moment_text(self.event.start)

    @property
    def ends_text(self):
        return time_text(self.event.end)

    @property
    def joins_text(self):
        return moment_text(self.event.join_opens_at)

    @property
    def credentials_text(self):
        return moment_text(self.event.credentials_open_at)

    @property
    def seconds_to_start(self):
        return int((self.event.start - self.now).total_seconds())

    @property
    def shows_countdown(self):
        return self.event.is_scheduled and self.now < self.event.start

    @property
    def countdown(self):
        return countdown_text(self.seconds_to_start)

    @property
    def seconds_to_change(self):
        moment = self.event.next_change_after(self.now)
        return int((moment - self.now).total_seconds()) + 1 if moment else None

    @property
    def accent(self):
        """The subject's colour, else the platform's, else the panel's."""

        subject = self.event.subject
        if subject and is_hex_color(subject.color):
            return safe_hex(subject.color)
        platform = self.event.platform
        return safe_hex(platform.color) if platform and platform.color else safe_hex("")

    @property
    def icon(self):
        return self.event.subject.icon if self.event.subject else "fa-video"


def _events():
    return OnlineEvent.objects.visible().select_related("platform", "subject")


def _events_plain():
    """Only what the badge reads: no description, no joins."""

    return OnlineEvent.objects.visible().only("pk", "created_at", "start_at", "end_at", "status")


def _attach_access(card, row):
    """Copies a row into its card, decrypting only what may be shown right now."""

    card.has_row = True
    card.has_personal_link = bool(row.url_encrypted)
    event = card.event
    now = card.now
    if not event.credentials_open_on(now):
        return
    try:
        secrets = row.read_secrets()
    except crypto.DecryptionFailed:
        # Details are logged, the family is told to contact the school; never a 500.
        logger.error("Online access row %s can't be decrypted with the configured keys", row.pk)
        card.credentials_failed = True
        return

    url = safe_https_url(secrets["url"]) or safe_https_url(event.join_url)
    card.username = row.username
    card.password = secrets["password"]
    card.access_code = secrets["access_code"]
    card.note = row.note
    if event.can_join_at(now):
        card.join_url = url
    else:
        card.test_url = url


def _attach_links(cards):
    """
    The links of the cards whose event was held: one query, or none. Their
    outside addresses stay out of the page: a card leads to ``link_target``.
    """

    held = {card.event.pk: card for card in cards if card.event.takes_links_at(card.now)}
    if held:
        for link in OnlineEventLink.objects.not_expired().filter(event__in=held).defer("url").order_by("pk"):
            held[link.event_id].links.append(link)


def _marked_cards(events, now):
    """Cards with «جدید» / «تغییر کرد» and nothing else; ``events`` come from ``changes.marks``."""

    cards = [EventCard(event=event, now=now) for event in events]
    for card in cards:
        if card.state != OnlineEvent.State.ENDED or card.event.is_postponed:
            card.is_new = changes.is_new(card.event, now)
            card.changed = [] if card.is_new else changes.changed_kinds(card.event)
    return cards


def _cards(events, enrollment, now):
    cards = _marked_cards(events, now)
    personal = {card.event.pk: card for card in cards if card.is_personal}
    if personal:
        # One query for both kinds of row; an occurrence's own row wins over its series' row (Phase 2, D3).
        series_ids = {card.event.series_id for card in personal.values() if card.event.series_id}
        owners = Q(event__in=personal)
        if series_ids:
            owners |= Q(series__in=series_ids)
        own, by_series = {}, {}
        for row in OnlineEventAccess.objects.live().filter(owners, student_id=enrollment.student_id):
            if row.event_id:
                own[row.event_id] = row
            else:
                by_series[row.series_id] = row
        for event_id, card in personal.items():
            row = own.get(event_id) or by_series.get(card.event.series_id)
            if row is not None:
                _attach_access(card, row)

    for card in cards:
        if card.event.access_mode == OnlineEvent.AccessMode.SHARED and card.event.can_join_at(now):
            card.join_url = safe_https_url(card.event.join_url)
    _attach_links(cards)
    return cards


def event_cards(enrollment, tab):
    """The cards of one tab of ``/student/online/``: three queries at most."""

    now = timezone.now()
    events = changes.marks(audience.visible_to(_events().in_tab(tab).in_order(tab), enrollment), enrollment.student_id)
    return _cards(events, enrollment, now)


def dashboard_cards(enrollment):
    """The dashboard's card: live first, then today's, then the next few."""

    now = timezone.now()
    events = changes.marks(audience.visible_to(_events().current_or_coming().in_order(), enrollment), enrollment.student_id)
    return _cards(events[:settings.ONLINE_DASHBOARD_ITEMS], enrollment, now)


def unseen_count(student_profile):
    """
    The sidebar badge (D11): live events, those starting within
    ``ONLINE_BADGE_DAYS`` and postponed ones, that are new or changed for the
    student. Without the limit a new weekly series would count every one of its
    occurrences. Two queries: the enrolment, then the events.
    """

    enrollment = current_enrollment(student_profile)
    if enrollment is None:
        return 0
    now = timezone.now()
    events = changes.marks(audience.visible_to(_events_plain().for_badge(changes.badge_days()), enrollment), enrollment.student_id)
    return sum(1 for event in events if changes.is_new(event, now) or changes.changed_kinds(event))


@dataclass
class JoinTarget:
    """Where «ورود» goes (D13): the link, or the student's own page with why not."""

    card: EventCard
    url: str = ""
    refusal: str = ""


def join_target(student_profile, pk, test=False):
    """
    The rules of the card, applied to one event: ``Http404`` outside the
    student's audience or without a current enrolment; otherwise a
    ``JoinTarget`` with the link, or the plain reason there is none.
    ``test`` («آزمایش ورود») follows the credentials window instead.
    """

    enrollment = current_enrollment(student_profile)
    if enrollment is None:
        raise Http404
    event = audience.visible_to(_events(), enrollment).filter(pk=pk).first()
    if event is None:
        raise Http404
    now = timezone.now()
    card = _cards([event], enrollment, now)[0]
    noun = event.kind_noun
    target = JoinTarget(card=card)
    if event.is_cancelled:
        target.refusal = f"این {noun} لغو شده است."
    elif event.is_postponed:
        target.refusal = f"این {noun} به تعویق افتاده است؛ زمان جدید اعلام می‌شود."
    elif card.state == OnlineEvent.State.ENDED:
        target.refusal = f"این {noun} تمام شده است."
    elif card.is_info_only:
        target.refusal = "این برنامه لینک ورود ندارد."
    elif card.is_personal and not card.has_row:
        target.refusal = "لینک شما هنوز ثبت نشده؛ با مدرسه تماس بگیرید."
    elif card.credentials_failed:
        target.refusal = "اطلاعات ورود شما باز نشد؛ با مدرسه تماس بگیرید."
    else:
        # The card's own links: set only inside the join window (or, for a test, the credentials window).
        target.url = (card.test_url or card.join_url) if test else card.join_url
        if target.url:
            pass
        elif not (card.has_personal_link or event.join_url):
            target.refusal = "این برنامه لینک ورود ندارد."
        else:
            target.refusal = f"زمان ورود به این {noun} هنوز نرسیده است."
    return target


# ----------------------------------------------------------------------
# The archive (Phase 3, §1)
# ----------------------------------------------------------------------

ARCHIVE_PER_PAGE = 20


def _midnight(day):
    """The start of a Jalali or Gregorian ``day`` in Tehran."""

    day = as_datetime(day)
    return timezone.make_aware(datetime(day.year, day.month, day.day))


def archive_start(enrollment, now):
    """
    How far back a student may look (D5): the start of their current academic
    year, or ``ONLINE_PAST_DAYS`` ago if that is earlier. The audience rule has
    no year, so without this an old event for a whole grade would open for this
    year's students. The archive page and ``link_target`` both use it.
    """

    return min(_midnight(enrollment.school_class.year.start_date), now - timedelta(days=settings.ONLINE_PAST_DAYS))


def archived_events(enrollment, now):
    """The ended events a current enrolment may still look at."""

    return audience.visible_to(_events().ended_since(archive_start(enrollment, now)), enrollment)


@dataclass
class LinkTarget:
    """Where a recording or «کارنامه» leads: the address, or why it doesn't open."""

    url: str = ""
    refusal: str = ""


def link_target(student_profile, pk):
    """``Http404`` unless the student may look at the link's event and it was held; an expired one says so."""

    enrollment = current_enrollment(student_profile)
    if enrollment is None:
        raise Http404
    held = archived_events(enrollment, timezone.now()).filter(status=OnlineEvent.Status.SCHEDULED)
    link = OnlineEventLink.objects.filter(pk=pk, event__in=held.order_by().values("pk")).first()
    if link is None:
        raise Http404
    if link.is_expired:
        return LinkTarget(refusal="مهلت دیدن این ضبط تمام شده است.")
    url = safe_https_url(link.url)
    return LinkTarget(url=url, refusal="" if url else "این لینک باز نشد؛ با مدرسه تماس بگیرید.")


def _next_month(day):
    return jdatetime.date(day.year + day.month // 12, day.month % 12 + 1, 1)


def _jalali_day(moment):
    """The Jalali date of ``moment`` in Tehran."""

    return to_jalali(timezone.localtime(moment).date())


def _month_value(day):
    return f"{day.year}-{day.month:02}"


def _first_of_month(value):
    """The first day of a ``_months`` value."""

    return jdatetime.date(int(value[:4]), int(value[5:]), 1)


def _starting_in_month(first):
    """The condition for events starting in the Jalali month of ``first``, by Tehran's clock."""

    return Q(start_at__gte=to_utc(_midnight(first)), start_at__lt=to_utc(_midnight(_next_month(first))))


def _months(first, last):
    """``[("1405-08", "آبان ۱۴۰۵")]``, from the month of ``first`` to that of ``last``."""

    day = first.replace(day=1)
    months = []
    while day <= last:
        months.append((_month_value(day), fa_digits(f"{jdatetime.date.j_months_fa[day.month - 1]} {day.year}")))
        day = _next_month(day)
    return months


def archive_page(student_profile, params):
    """
    ``/student/online/archive/``: what the student may look at, newest first,
    by ``subject``, ``month`` and ``linked``; an unknown value is ignored. Five
    queries at most (enrolment, subjects, count, events, links). No access row
    is read: an ended event shows none.
    """

    enrollment = current_enrollment(student_profile)
    if enrollment is None:
        return {"has_enrollment": False, "tab": "archive", "tabs": Tab.choices, "cards": []}
    now = timezone.now()
    events = archived_events(enrollment, now)
    subjects = list(Subject.objects.filter(pk__in=events.order_by().values("subject")).order_by("name", "pk"))
    months = _months(_jalali_day(archive_start(enrollment, now)), _jalali_day(now))[::-1]

    filters = {}
    subject = params.get("subject", "")
    if subject in {str(item.pk) for item in subjects}:
        filters["subject"] = subject
        events = events.filter(subject=subject)
    month = params.get("month", "")
    if month in dict(months):
        filters["month"] = month
        events = events.filter(_starting_in_month(_first_of_month(month)))
    if params.get("linked") == "1":
        filters["linked"] = "1"
        events = events.filter(
            Exists(OnlineEventLink.objects.not_expired().filter(event=OuterRef("pk"))),
            status=OnlineEvent.Status.SCHEDULED,
        )

    page = Paginator(events.in_order(Tab.PAST), ARCHIVE_PER_PAGE).get_page(params.get("page"))
    cards = [EventCard(event=event, now=now) for event in page]
    _attach_links(cards)

    def page_url(number):
        return "?" + urlencode({**filters, "page": number})

    return {
        "has_enrollment": True,
        "tab": "archive",
        "tabs": Tab.choices,
        "cards": cards,
        "page": page,
        "previous_url": page_url(page.previous_page_number()) if page.has_previous() else "",
        "next_url": page_url(page.next_page_number()) if page.has_next() else "",
        "subjects": subjects,
        "months": months,
        "filters": filters,
        "year": enrollment.school_class.year,
    }


# ----------------------------------------------------------------------
# The calendar (Phase 3, Part B, D11-D13)
# ----------------------------------------------------------------------

def calendar_events(enrollment, now):
    """What the student's tabs and archive hold together: the calendar shows nothing they don't."""

    return audience.visible_to(
        _events().ended_since(archive_start(enrollment, now)) | _events().current_or_coming(), enrollment
    )


@dataclass
class CalendarItem:
    """An event on the calendar: title, time and status, and where its card is."""

    card: EventCard
    has_announcement: bool = False
    #: The archive's page (of this month) with the card, when the event is on none of the tabs.
    archive_page: int = None
    #: The whole day is closed for the student's class.
    on_closed_day: bool = False

    @property
    def event(self):
        return self.card.event

    @property
    def tab(self):
        return self.event.tab

    @property
    def times(self):
        """«۱۰:۰۰ تا ۱۱:۰۰»; an end on a later day is written with its date."""

        start, end = timezone.localtime(self.event.start), timezone.localtime(self.event.end)
        same_day = (end - timedelta(microseconds=1)).date() == start.date()
        return f"{time_text(start)} تا {time_text(end) if same_day else moment_text(end)}"

    @property
    def closed_day_note(self):
        """An event still on although school is closed (D12): say so, a family would assume it is off."""

        if not (self.on_closed_day and self.event.is_scheduled):
            return ""
        noun = self.event.kind_noun
        if self.card.is_info_only:  # nothing online about it
            return f"مدرسه تعطیل است؛ این {noun} لغو نشده است"
        if self.card.is_past:
            return f"مدرسه تعطیل بود؛ این {noun} آنلاین برگزار شد"
        return f"مدرسه تعطیل است؛ این {noun} آنلاین برگزار می‌شود"


@dataclass
class CalendarDay:
    date: jdatetime.date
    is_today: bool = False
    #: The ``CalendarEvent`` closing the student's class all day, or only some of its bells.
    closure: object = None
    partial_closure: object = None
    items: list = field(default_factory=list)

    @property
    def is_empty(self):
        return not (self.items or self.closure or self.partial_closure)

    @property
    def weekday(self):
        return WEEKDAYS[self.date.weekday()]

    @property
    def column(self):
        """1 (Saturday) to 7."""

        return self.date.weekday() + 1


def _archive_pages(cards):
    """
    ``{event id: page}`` of the ended events of one month in the archive
    filtered by that month: the same events in the same order.
    """

    ended = sorted((card for card in cards if card.is_past), key=lambda card: (card.event.end, card.event.pk), reverse=True)
    return {card.event.pk: index // ARCHIVE_PER_PAGE + 1 for index, card in enumerate(ended)}


def calendar_page(student_profile, month=""):
    """
    ``/student/online/calendar/``: one month of the student's events and of
    their class's closures; ``Http404`` for a month outside the range. The
    queries don't depend on the data: enrolment, events, announcements and
    the closures with their scopes. No access row or link is read, and nothing
    is marked as seen.
    """

    enrollment = current_enrollment(student_profile)
    if enrollment is None:
        return {"has_enrollment": False, "tab": "calendar", "tabs": Tab.choices}
    now = timezone.now()
    today = _jalali_day(now)
    school_class = enrollment.school_class
    months = _months(_jalali_day(archive_start(enrollment, now)), max(to_jalali(school_class.year.end_date), today))
    labels = dict(months)
    month = month or _month_value(today)
    if month not in labels:
        raise Http404
    first = _first_of_month(month)
    last = _next_month(first) - timedelta(days=1)

    postponed = Q(status=OnlineEvent.Status.POSTPONED)
    events = calendar_events(enrollment, now).filter(postponed | _starting_in_month(first))
    events = events.with_tab().defer("join_url", "description").order_by("start_at", "pk")
    cards = _marked_cards(changes.marks(events, enrollment.student_id), now)
    # Exactly what the dashboard shows now, its limit included, so the mark never leads to nothing (D13).
    announced = {banner.announcement.event_id for banner in banners(enrollment)}
    archive_pages = _archive_pages(cards)
    closures = Closures.between(
        first, last, academic_year=school_class.year_id, branch=school_class.branch_id, grade=school_class.grade_id
    )

    days = {}
    for gregorian in date_range(first, last):
        day = to_jalali(gregorian)
        days[day] = CalendarDay(
            date=day,
            is_today=day == today,
            closure=closures.event_for(gregorian, school_class),
            partial_closure=closures.partial_event_for(gregorian, school_class),
        )
    undated = []
    for card in cards:
        item = CalendarItem(card=card, has_announcement=card.event.pk in announced)
        if card.event.is_postponed:
            undated.append(item)
            continue
        day = days[_jalali_day(card.event.start)]
        item.on_closed_day = day.closure is not None
        if not item.tab:
            item.archive_page = archive_pages[card.event.pk]
        day.items.append(item)

    position = [value for value, _ in months].index(month)
    return {
        "has_enrollment": True,
        "tab": "calendar",
        "tabs": Tab.choices,
        "month": month,
        "month_label": labels[month],
        "month_name": jdatetime.date.j_months_fa[first.month - 1],
        "previous_month": months[position - 1] if position else None,
        "next_month": months[position + 1] if position + 1 < len(months) else None,
        "this_month": _month_value(today),
        "days": list(days.values()),
        "is_empty_month": all(day.is_empty for day in days.values()),
        "undated": undated,
        "weekdays": WEEKDAYS,
    }


def refresh_seconds(cards):
    """When a page must fetch itself again because a card changes, or ``None``."""

    seconds = [card.seconds_to_change for card in cards if card.seconds_to_change is not None]
    return min(seconds) if seconds else None


# ----------------------------------------------------------------------
# Announcements
# ----------------------------------------------------------------------

@dataclass
class Banner:
    announcement: Announcement
    event_note: str = ""
    seconds_to_event: int = None
    countdown: str = ""

    @property
    def needs_ack(self):
        """Waiting for «متوجه شدم»: it can't be closed until then (D15)."""

        return self.announcement.requires_ack and not getattr(self.announcement, "acknowledged", False)

    @property
    def acknowledged(self):
        return self.announcement.requires_ack and getattr(self.announcement, "acknowledged", False)

    @property
    def can_close(self):
        return self.announcement.can_be_dismissed and not self.needs_ack


def _banner(announcement, now):
    banner = Banner(announcement=announcement)
    event = announcement.event
    if event is None or not event.is_active:
        return banner
    if event.is_cancelled:
        banner.event_note = "این برنامه لغو شده است."
    elif event.is_postponed:
        banner.event_note = "این برنامه به تعویق افتاده است؛ زمان جدید اعلام می‌شود."
    elif now < event.start:
        banner.seconds_to_event = int((event.start - now).total_seconds())
        banner.countdown = countdown_text(banner.seconds_to_event)
    return banner


def live_announcements(enrollment):
    """All the announcements a student may see right now, before any are dismissed; for the dismiss view."""

    return audience.visible_to(Announcement.objects.live(), enrollment)


def banners(enrollment):
    """At most ``ANNOUNCEMENT_MAX_VISIBLE``, by order of importance. One query."""

    if enrollment is None:
        return []
    now = timezone.now()
    announcements = (
        live_announcements(enrollment)
        .not_dismissed_by(enrollment.student_id)
        .with_ack_of(enrollment.student_id)
        .in_order()
        .select_related("event")[:settings.ANNOUNCEMENT_MAX_VISIBLE]
    )
    return [_banner(announcement, now) for announcement in announcements]


# ----------------------------------------------------------------------
# Pages
# ----------------------------------------------------------------------

def online_page(student_profile, tab):
    enrollment = current_enrollment(student_profile)
    cards = event_cards(enrollment, tab) if enrollment else []
    return {
        "has_enrollment": enrollment is not None,
        "tab": tab,
        "tabs": Tab.choices,
        "cards": cards,
        "refresh_seconds": refresh_seconds(cards),
        "past_days": settings.ONLINE_PAST_DAYS,
    }


def dashboard_block(student_profile):
    enrollment = current_enrollment(student_profile)
    cards = dashboard_cards(enrollment) if enrollment else []
    return {
        "online_cards": cards,
        "online_refresh_seconds": refresh_seconds(cards),
        "banners": banners(enrollment),
    }
