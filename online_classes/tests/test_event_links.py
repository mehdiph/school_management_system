"""
Recordings and «کارنامه» (Phase 3, D1, D2): the rules of a link, the admin's
rows, and that nothing else of an event touches or is touched by one.
"""

from datetime import timedelta
from unittest.mock import patch

import jdatetime
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase

from online_classes import services
from online_classes.forms import DayField, EventLinkForm
from online_classes.models import OnlineEvent, OnlineEventChange, OnlineEventLink
from online_classes.models.link import ONE_RESULTS, SHARED_LINK_WARNING
from online_classes.series import sync_series
from online_classes.testing import NOW, make_event, make_link, make_series

from .test_admin import AdminBase, change
from .test_series import jdate

Kind = OnlineEventLink.Kind
Status = OnlineEvent.Status


def held_event(targets=None, **fields):
    """A session that ended an hour ago."""

    fields.setdefault("start_at", NOW - timedelta(hours=2))
    return make_event(targets, **fields)


class LinkRuleTests(AdminBase, TestCase):
    def setUp(self):
        super().setUp()
        self.event = held_event()

    def form(self, **data):
        return EventLinkForm({"kind": "recording", "title": "بخش اول", "url": "https://aparat.example/v/1", **data},
                             instance=OnlineEventLink(event=self.event))

    def test_https_only_and_no_user_in_the_address(self):
        for url in ("http://x.example/v", "javascript:alert(1)", "https://aparat.com@evil.example/v", "/media/x.mp4", ""):
            with self.subTest(url):
                self.assertIn("url", self.form(url=url).errors)

    def test_any_domain_whatever_the_platform_allows(self):
        self.platform.allowed_domains = "skyroom.online"
        self.platform.save()
        self.event.platform = self.platform
        self.event.save()
        self.assertTrue(self.form().is_valid())

    def test_invisible_marks_are_removed(self):
        form = self.form(url="\u200fhttps://x.example/v\u200e")
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.save(commit=False).url, "https://x.example/v")

    def test_a_recording_needs_a_title_and_results_do_not(self):
        self.assertIn("title", self.form(title="").errors)
        results = self.form(kind="results", title="")
        self.assertTrue(results.is_valid(), results.errors)
        self.assertEqual(results.instance.title, "کارنامه")

    def test_only_a_recording_has_a_last_day(self):
        self.assertIn("available_until", self.form(kind="results", available_until="1405/09/01").errors)
        self.assertIn("available_until", self.form(available_until="1405/13/01").errors)
        form = self.form(available_until="۱۴۰۵/۰۹/۰۱")
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["available_until"], jdatetime.date(1405, 9, 1))
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_link(self.event, kind=Kind.RESULTS, available_until=jdate(20))

    def test_the_day_field_reads_back_what_it_shows(self):
        field = DayField(required=False)
        day = jdatetime.date(1405, 9, 1)
        self.assertEqual(field.to_python(field.prepare_value(day)), day)
        self.assertFalse(field.has_changed(day, "1405/09/01"))
        self.assertFalse(field.has_changed(None, ""))
        self.assertTrue(field.has_changed(day, ""))
        self.assertTrue(field.has_changed(day, "x"))
        with self.assertRaises(ValidationError):
            field.to_python("1405/09/01 10:00")

    def test_the_last_day_ends_at_midnight_in_tehran(self):
        link = make_link(self.event, available_until=jdate(12))  # NOW is that day, 10:00
        for moment, expired in ((NOW, False), (NOW.replace(hour=23, minute=59), False), (NOW + timedelta(hours=14), True)):
            with self.subTest(moment), patch("django.utils.timezone.now", return_value=moment):
                self.assertEqual(link.is_expired, expired)
                self.assertEqual(OnlineEventLink.objects.not_expired().exists(), not expired)

    def test_one_results_link_per_event(self):
        make_link(self.event, kind=Kind.RESULTS)
        make_link(held_event(), kind=Kind.RESULTS)
        for _ in range(2):
            make_link(self.event)
        with self.assertRaises(ValidationError):
            services.save_link(OnlineEventLink(event=self.event, kind=Kind.RESULTS, title="x", url="https://x.example"), self.superuser)
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_link(self.event, kind=Kind.RESULTS)

    def test_only_a_held_event_takes_one(self):
        for event in (make_event(), make_event(start_at=NOW), held_event(status=Status.CANCELLED), held_event(status=Status.POSTPONED)):
            with self.subTest(event=event.status, start=event.start), self.assertRaises(ValidationError):
                services.save_link(OnlineEventLink(event=event, title="x", url="https://x.example"), self.superuser)
        self.assertFalse(OnlineEventLink.objects.exists())

    def test_a_copy_of_the_event_has_none(self):
        make_link(self.event)
        self.assertFalse(services.duplicate_event(self.event).links.exists())


class AdminLinkTests(AdminBase, TestCase):
    def data(self, event, *links, **overrides):
        """The event's own form unchanged, with ``links`` as the posted rows."""

        rows = {"links-TOTAL_FORMS": len(links), "links-INITIAL_FORMS": sum("id" in link for link in links)}
        for number, link in enumerate(links):
            for name, value in {"event": event.pk, "kind": "recording", **link}.items():
                rows[f"links-{number}-{name}"] = value
        page = self.client.get(change(event.pk))
        form = page.context["adminform"].form
        own = {}
        for bound in form:
            value = bound.value()
            if value is True:
                own[bound.name] = "on"
            elif value is not None and value is not False and value != "":
                own[bound.name] = [getattr(v, "pk", v) for v in value] if isinstance(value, (list, tuple)) else bound.field.prepare_value(value)
        return {**own, **rows, "access_rows-TOTAL_FORMS": 0, "access_rows-INITIAL_FORMS": 0, **overrides}

    def save(self, event, *links, **overrides):
        response = self.client.post(change(event.pk), self.data(event, *links, **overrides))
        self.assertEqual(response.status_code, 302, getattr(response, "context", None) and response.context["errors"])

    def test_rows_only_on_an_event_that_was_held(self):
        shown = self.client.get(change(held_event().pk))
        self.assertContains(shown, "links-TOTAL_FORMS")
        self.assertContains(shown, SHARED_LINK_WARNING)
        for event in (make_event(), held_event(status=Status.CANCELLED, status_note="x"), held_event(status=Status.POSTPONED, status_note="x")):
            self.assertNotContains(self.client.get(change(event.pk)), "links-TOTAL_FORMS")

    def test_add_change_and_delete(self):
        event = held_event()
        self.save(event, {"title": "بخش اول", "url": "https://x.example/1", "available_until": "1405/09/01"})
        link = event.links.get()
        self.assertEqual((link.created_by, link.available_until), (self.superuser, jdatetime.date(1405, 9, 1)))
        self.save(event, {"id": link.pk, "title": "بخش یک", "url": "https://x.example/1"})
        link.refresh_from_db()
        self.assertEqual((link.title, link.available_until), ("بخش یک", None))
        self.save(event, {"id": link.pk, "title": "بخش یک", "url": "https://x.example/1", "DELETE": "on"})
        self.assertFalse(event.links.exists())

    def test_one_results_link(self):
        event = held_event()
        results = {"kind": "results", "url": "https://x.example/r"}
        response = self.client.post(change(event.pk), self.data(event, results, results))
        self.assertContains(response, ONE_RESULTS)
        self.save(event, results)
        stored = {"id": event.links.get().pk, "title": "کارنامه", **results}
        self.assertContains(self.client.post(change(event.pk), self.data(event, stored, results)), ONE_RESULTS)
        self.save(event, {**stored, "url": "https://x.example/new"})
        self.assertEqual(event.links.get().url, "https://x.example/new")

    def test_a_link_never_detaches_an_occurrence_or_enters_the_change_log(self):
        series = make_series(self.year)
        sync_series(series, now=NOW - timedelta(days=5))
        occurrence = series.occurrences.get(occurrence_date=jdate(11))  # yesterday
        self.save(occurrence, {"title": "ضبط", "url": "https://x.example/1"})
        occurrence.refresh_from_db()
        self.assertFalse(occurrence.detached)
        self.assertFalse(occurrence.status_by_hand)
        self.assertFalse(OnlineEventChange.objects.exists())
        series.title = "عنوان تازه"
        series.save()
        before = list(OnlineEventLink.objects.values())
        sync_series(series)
        self.assertEqual(list(OnlineEventLink.objects.values()), before)

    def test_a_later_cancelled_event_still_lists_its_links_but_takes_no_more(self):
        event = held_event(status=Status.CANCELLED, status_note="x")
        link = make_link(event)
        page = self.client.get(change(event.pk))
        formset = next(f.formset for f in page.context["inline_admin_formsets"] if f.formset.model is OnlineEventLink)
        self.assertEqual([form.instance for form in formset.forms], [link])

    def test_a_page_opened_before_the_end_still_saves(self):
        event = held_event()
        data = {key: value for key, value in self.data(event).items() if not key.startswith("links-")}
        self.assertEqual(self.client.post(change(event.pk), data).status_code, 302)

    def test_a_branch_admin_only_on_events_of_their_branches(self):
        wide, inside = held_event(), held_event({"branches": [self.branch_a]})
        self.branch_admin(self.branch_a)
        self.assertNotContains(self.client.get(change(wide.pk)), "links-TOTAL_FORMS")
        self.client.post(change(wide.pk), {"links-TOTAL_FORMS": 1, "links-INITIAL_FORMS": 0, "links-0-title": "x", "links-0-url": "https://x.example"})
        self.assertFalse(wide.links.exists())
        self.save(inside, {"title": "x", "url": "https://x.example/1"})
        self.assertTrue(inside.links.exists())
