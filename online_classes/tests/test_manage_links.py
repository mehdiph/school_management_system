"""
Recordings and «کارنامه» in the panels (Phase 3, D3): who may add, change and
delete which link, and what the page says to a teacher who may not.
"""

from datetime import timedelta

from django.test import TestCase

from core.testing import make_class_subject, make_school_class
from online_classes.models import OnlineEvent, OnlineEventChange, OnlineEventLink
from online_classes.models.link import ONE_RESULTS, SHARED_LINK_WARNING
from online_classes.permissions import NO_SUBJECT, OTHER_CLASSES
from online_classes.series import sync_series
from online_classes.testing import NOW, make_event, make_group, make_link, make_series

from .. import audience
from .test_manage import PanelPageBase, url
from .test_series import jdate

HELD = {"start_at": NOW - timedelta(hours=2)}
DATA = {"kind": "recording", "title": "بخش اول", "url": "https://aparat.example/v/1"}


class LinkPageBase(PanelPageBase):
    def held(self, targets=None, **fields):
        """A held event an admin made; maths for class a1 unless told otherwise."""

        fields.setdefault("subject", self.maths)
        return make_event(targets or {"classes": [self.class_a1]}, **{**HELD, **fields})

    def add(self, event, /, **data):
        return self.client.post(url("event_links", event.pk), {**DATA, **data})

    def refused(self, event):
        """Every link page of ``event`` is a 404 and nothing is written, for the logged-in user."""

        link = event.links.first() or make_link(event)
        before = list(OnlineEventLink.objects.order_by("pk").values())
        for response in (
            self.client.get(url("event_links", event.pk)), self.add(event),
            self.client.get(url("event_link", event.pk, link.pk)),
            self.client.post(url("event_link", event.pk, link.pk), DATA),
            self.client.post(url("event_link_delete", event.pk, link.pk)),
        ):
            self.assertEqual(response.status_code, 404)
        self.assertEqual(list(OnlineEventLink.objects.order_by("pk").values()), before)


class OwnerTests(LinkPageBase, TestCase):
    def test_the_author_manages_every_link(self):
        for user in (self.teacher, self.supporter):
            with self.subTest(user=user.role):
                event = self.own_event(user, **HELD)
                self.login(user)
                self.assertContains(self.client.get(url("event", event.pk)), url("event_links", event.pk))
                self.assertContains(self.client.get(url("event_links", event.pk)), SHARED_LINK_WARNING)
                self.assertRedirects(self.add(event, available_until="1405/09/01"), url("event_links", event.pk))
                self.assertEqual(event.links.get().created_by, user)
                theirs = make_link(event, title="ضبط مدیر")
                self.client.post(url("event_link", event.pk, theirs.pk), {**DATA, "title": "تازه"})
                theirs.refresh_from_db()
                self.assertEqual((theirs.title, theirs.updated_by), ("تازه", user))
                self.assertRedirects(
                    self.client.post(url("event_link_delete", event.pk, theirs.pk)), url("event_links", event.pk)
                )
                self.assertEqual(event.links.count(), 1)

    def test_only_a_held_event(self):
        self.login(self.teacher)
        for fields in ({}, {**HELD, "status": "cancelled"}, {**HELD, "status": "postponed"}):
            event = self.own_event(**fields)
            with self.subTest(fields):
                self.assertNotContains(self.client.get(url("event", event.pk)), url("event_links", event.pk))
                self.refused(event)

    def test_an_event_that_left_their_classes(self):
        event = self.own_event(targets={"classes": [self.class_b1]}, **HELD)
        self.login(self.teacher)
        self.refused(event)

    def test_deleting_takes_a_post(self):
        event = self.own_event(**HELD)
        link = make_link(event)
        self.login(self.teacher)
        self.assertEqual(self.client.get(url("event_link_delete", event.pk, link.pk)).status_code, 405)
        self.assertContains(self.client.get(url("event_link", event.pk, link.pk)), url("event_link_delete", event.pk, link.pk))

    def test_the_forms_rules(self):
        event = self.own_event(**HELD)
        self.login(self.teacher)
        self.assertIn("url", self.add(event, url="http://x.example").context["form"].errors)
        self.assertIn("title", self.add(event, title="").context["form"].errors)
        self.assertEqual(self.add(event, kind="results", title="").status_code, 302)
        self.assertContains(self.add(event, kind="results"), ONE_RESULTS)
        results = event.links.get()
        self.assertEqual(self.client.post(url("event_link", event.pk, results.pk), {**DATA, "kind": "results"}).status_code, 302)

    def test_forged_fields_and_ids(self):
        event, other = self.own_event(**HELD), self.held({"classes": [self.class_b1]})
        elsewhere = make_link(other)
        self.login(self.teacher)
        self.add(event, event=other.pk, created_by=self.colleague.pk)
        self.assertEqual((event.links.count(), other.links.count()), (1, 1))
        self.assertEqual(event.links.get().created_by, self.teacher)
        self.assertEqual(self.client.get(url("event_link", event.pk, elsewhere.pk)).status_code, 404)
        self.assertEqual(self.client.post(url("event_link_delete", event.pk, elsewhere.pk)).status_code, 404)
        self.assertEqual(self.client.get(url("event_link", event.pk, 10**30)).status_code, 404)
        self.assertTrue(other.links.exists())


class SubjectTeacherTests(LinkPageBase, TestCase):
    """A teacher who didn't make the event, usually a weekly class made by the school."""

    def report(self, event):
        return self.client.get(url("report_event", event.pk) + "?tab=past")

    def test_a_weekly_session_of_their_lesson(self):
        series = make_series(self.year, {"classes": [self.class_a1]}, subject=self.maths)
        sync_series(series, now=NOW - timedelta(days=5))
        occurrence = series.occurrences.get(occurrence_date=jdate(11))  # yesterday
        self.login(self.teacher)
        self.assertContains(self.report(occurrence), url("event_links", occurrence.pk))
        self.assertRedirects(self.add(occurrence), url("event_links", occurrence.pk))
        occurrence.refresh_from_db()
        self.assertFalse(occurrence.detached)
        self.assertFalse(OnlineEventChange.objects.exists())
        sync_series(series)
        self.assertEqual(occurrence.links.get().created_by, self.teacher)

    def test_only_their_own_links(self):
        event = self.held()
        admins = make_link(event, title="ضبط مدیر", url="https://files.example/of-the-admin")
        self.login(self.teacher)
        self.add(event)
        mine = event.links.exclude(pk=admins.pk).get()
        page = self.client.get(url("event_links", event.pk))
        self.assertContains(page, "ضبط مدیر")
        self.assertNotContains(page, "of-the-admin")
        self.assertNotContains(page, url("event_link", event.pk, admins.pk))
        for method in ("get", "post"):
            self.assertEqual(getattr(self.client, method)(url("event_link", event.pk, admins.pk), DATA).status_code, 404)
        self.assertEqual(self.client.post(url("event_link_delete", event.pk, admins.pk)).status_code, 404)
        self.assertEqual(self.client.post(url("event_link", event.pk, mine.pk), {**DATA, "title": "نو"}).status_code, 302)
        self.assertEqual(self.client.post(url("event_link_delete", event.pk, mine.pk)).status_code, 302)
        self.assertEqual(list(event.links.all()), [admins])

    def test_a_second_results_link_is_refused_without_naming_the_first(self):
        event = self.held()
        make_link(event, kind="results")
        self.login(self.teacher)
        self.assertContains(self.add(event, kind="results"), ONE_RESULTS)

    def test_every_class_it_reaches_must_be_theirs(self):
        parallel = make_school_class(self.branch_a, self.grade_1, self.year)
        newcomer = self.enrol(parallel)
        both = {"classes": [self.class_a1, parallel]}
        shared = [
            self.held(both), self.held({"grades": [self.grade_1]}), self.held({"branches": [self.branch_a]}),
            self.held({"classes": [self.class_a1], "students": [newcomer]}),
            self.held({"classes": [self.class_a1], "groups": [make_group(self.branch_a, self.year, [newcomer])]}),
            make_event(subject=self.maths, **HELD),
            self.held({"classes": [self.class_a1, self.class_a2]}),  # a2 is theirs, but not in maths
        ]
        self.login(self.teacher)
        for event in shared:
            with self.subTest(audience.reached_enrollments(event).count()):
                page = self.report(event)
                self.assertContains(page, OTHER_CLASSES)
                self.assertNotContains(page, url("event_links", event.pk))
                self.refused(event)
        make_class_subject(parallel, self.maths, self.assignment)
        self.assertNotContains(self.report(shared[0]), OTHER_CLASSES)
        self.assertEqual(self.add(shared[0]).status_code, 302)

    def test_losing_the_right_closes_their_own_link_too(self):
        event = self.held()
        self.login(self.teacher)
        self.add(event)
        event.classes.add(self.class_a2)
        self.refused(event)

    def test_an_event_without_a_subject_says_so(self):
        event = self.held(subject=None)
        self.login(self.teacher)
        self.assertContains(self.report(event), NO_SUBJECT)
        self.refused(event)

    def test_nothing_is_said_before_the_event_is_held(self):
        self.login(self.teacher)
        for event in (make_event({"classes": [self.class_a1]}), self.held(subject=None, status="cancelled")):
            self.assertNotContains(self.report(event), NO_SUBJECT)

    def test_another_subjects_teacher_and_supporters_reach_nothing(self):
        event = self.held()
        for user in (self.colleague, self.supporter, self.other_supporter):
            with self.subTest(user=user):
                self.login(user)
                self.refused(event)
        self.login(self.supporter)
        for held in (event, self.held(subject=None)):
            page = self.report(held)
            self.assertNotContains(page, url("event_links", held.pk))
            for sentence in (NO_SUBJECT, OTHER_CLASSES):
                self.assertNotContains(page, sentence)

    def test_a_superuser_teacher_gets_no_more(self):
        self.colleague.is_superuser = self.colleague.is_staff = True
        self.colleague.save()
        self.login(self.colleague)
        self.refused(self.held())

    def test_an_inactive_event(self):
        event = self.held(is_active=False)
        self.login(self.teacher)
        self.refused(event)


class ReachRuleTests(LinkPageBase, TestCase):
    def test_reaching_beyond_agrees_with_the_audience_rule(self):
        ids = {self.class_a1.pk}
        for targets in (
            None, {}, {"classes": [self.class_a1]}, {"classes": [self.class_a1, self.class_a2]},
            {"grades": [self.grade_1]}, {"branches": [self.branch_a], "grades": [self.grade_1]},
            {"students": [self.student_b1]}, {"branches": [self.branch_b]},
            {"classes": [self.class_a1, self.class_a2], "excluded_students": [self.student_a2]},
        ):
            with self.subTest(targets):
                event = make_event(targets, **HELD)
                expected = audience.reached_enrollments(event).exclude(school_class__in=ids).exists()
                found = OnlineEvent.objects.filter(audience.reaches_beyond_classes(OnlineEvent, ids), pk=event.pk).exists()
                self.assertEqual(found, expected)
