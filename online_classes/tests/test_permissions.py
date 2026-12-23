"""The panels' scope and ownership rules (Phase 2, Part B, D20, D21, D28); the pages are tested in ``test_manage*``."""

from unittest.mock import patch

import jdatetime
from django.test import TestCase

from core.testing import make_academic_year, make_class_subject, make_school_class
from online_classes.models import Announcement, OnlineEvent
from online_classes.permissions import own_items, reported_items, supervisor_scope, teacher_scope, with_ownership
from online_classes.series import sync_series
from online_classes.testing import NOW, PanelMixin, make_announcement, make_event, make_group, make_series, set_targets
from school.models import ClassSubject, SchoolClass


class ScopeBase(PanelMixin, TestCase):
    def setUp(self):
        self.make_panels()
        clock = patch("django.utils.timezone.now", return_value=NOW)
        clock.start()
        self.addCleanup(clock.stop)

    def of(self, user):
        user = type(user).objects.get(pk=user.pk)  # no cached relations
        if user.role == "teacher":
            return teacher_scope(user, user.staff_profile.teacher_profile)
        return supervisor_scope(user, user.supervisor_profile)

    def classes_of(self, user):
        return set(self.of(user).class_ids)


class ScopeTests(ScopeBase):
    def test_teacher_has_the_classes_they_teach(self):
        self.assertEqual(self.classes_of(self.teacher), {self.class_a1.pk, self.class_a2.pk})
        self.assertEqual(self.classes_of(self.colleague), {self.class_a1.pk})

    def test_supporter_has_their_assigned_classes(self):
        make_school_class(self.branch_a, self.grade_1, self.year)  # same branch and grade, not assigned
        self.assertEqual(self.classes_of(self.supporter), {self.class_a1.pk})

    def test_teacher_loses_a_class_when_any_part_ends(self):
        ClassSubject.objects.filter(pk=self.science_a2.pk).update(is_active=False)
        self.assertEqual(self.classes_of(self.teacher), {self.class_a1.pk})
        SchoolClass.objects.filter(pk=self.class_a1.pk).update(is_active=False)
        self.assertEqual(self.classes_of(self.teacher), set())
        self.assertEqual(self.classes_of(self.supporter), set())

    def test_an_ended_assignment_gives_nothing(self):
        self.assignment.status = "terminated"
        self.assignment.save()
        self.assertEqual(self.classes_of(self.teacher), set())
        self.assignment.status, self.assignment.end_date = "active", jdatetime.date(1400, 1, 1)
        self.assignment.save()
        self.assertEqual(self.classes_of(self.teacher), set())

    def test_another_year_gives_nothing(self):
        self.year.is_current = False
        self.year.save()
        make_academic_year(start_date=jdatetime.date(1406, 7, 1), is_current=True)
        self.assertEqual(self.classes_of(self.teacher), set())
        self.assertEqual(self.classes_of(self.supporter), set())

    def test_a_superuser_gets_no_more(self):
        for user in (self.teacher, self.supporter):
            before = self.classes_of(user)
            user.is_superuser = True
            user.save()
            self.assertEqual(self.classes_of(user), before)


class OwnershipTests(ScopeBase):
    def owns(self, item, user=None):
        return own_items(self.of(user or self.teacher), type(item)).filter(pk=item.pk).exists()

    def test_own_item_for_own_classes(self):
        event = make_event({"classes": [self.class_a1, self.class_a2]}, created_by=self.teacher)
        self.assertTrue(self.owns(event))
        self.assertFalse(self.owns(event, self.colleague))
        self.assertFalse(self.owns(event, self.supporter))

    def test_someone_elses_item_for_the_same_class(self):
        self.assertFalse(self.owns(make_event({"classes": [self.class_a1]}, created_by=self.colleague)))
        self.assertFalse(self.owns(make_event({"classes": [self.class_a1]})))

    def test_any_other_target_takes_it_out_of_scope(self):
        group = make_group(self.branch_a, self.year, [self.student_a1])
        for name, value in (
            ("branches", self.branch_a), ("grades", self.grade_1), ("students", self.student_a1), ("groups", group),
            ("classes", self.class_b1),
        ):
            with self.subTest(name):
                event = make_event({"classes": [self.class_a1]}, created_by=self.teacher)
                getattr(event, name).add(value)
                self.assertFalse(self.owns(event))
        self.assertFalse(self.owns(make_event({"classes": [self.class_a1]}, created_by=self.teacher, is_whole_school=True)))
        self.assertFalse(self.owns(make_event({}, created_by=self.teacher)), "no class at all")

    def test_an_exclusion_does_not_matter(self):
        event = make_event(
            {"classes": [self.class_a1], "excluded_students": [self.student_b1]}, created_by=self.teacher
        )
        self.assertTrue(self.owns(event))

    def test_occurrences_of_an_admin_series_are_never_own(self):
        series = make_series(self.year, {"classes": [self.class_a1]}, created_by=self.teacher)
        sync_series(series)
        self.assertTrue(OnlineEvent.objects.filter(created_by=self.teacher).exists())
        self.assertFalse(own_items(self.of(self.teacher), OnlineEvent).exists())
        self.assertFalse(with_ownership(self.of(self.teacher), OnlineEvent).exists())

    def test_an_urgent_announcement_is_the_admins(self):
        banner = make_announcement({"classes": [self.class_a1]}, created_by=self.supporter)
        self.assertTrue(self.owns(banner, self.supporter))
        banner.level = Announcement.Level.URGENT
        banner.save()
        self.assertFalse(self.owns(banner, self.supporter))

    def test_an_item_that_left_the_scope_is_marked(self):
        event = make_event({"classes": [self.class_a1]}, created_by=self.teacher)
        scope = self.of(self.teacher)
        self.assertTrue(with_ownership(scope, OnlineEvent).get(pk=event.pk).is_own)
        event.classes.add(self.class_b1)
        self.assertFalse(with_ownership(scope, OnlineEvent).get(pk=event.pk).is_own)


class ReportedItemsTests(ScopeBase):
    def reported(self, user, model=OnlineEvent):
        return set(reported_items(self.of(user), model))

    def test_every_kind_of_target_counts(self):
        reaching = [
            make_event(),
            make_event({"branches": [self.branch_a]}),
            make_event({"grades": [self.grade_1]}),
            make_event({"classes": [self.class_a1]}),
            make_event({"students": [self.student_a1]}),
            make_event({"groups": [make_group(self.branch_a, self.year, [self.student_a1])]}),
        ]
        make_event({"classes": [self.class_b1]})
        make_event({"branches": [self.branch_b]})
        make_event({"branches": [self.branch_b], "grades": [self.grade_1]})
        make_event({"students": [self.student_b1]})
        make_event({"classes": [self.class_a1], "excluded_students": [self.student_a1]})
        make_event({"classes": [self.class_a1]}, is_active=False)
        self.assertEqual(self.reported(self.supporter), set(reaching))
        self.assertEqual(self.reported(self.colleague), set(reaching))

    def test_series_occurrences_count(self):
        sync_series(make_series(self.year, {"classes": [self.class_a1]}))
        self.assertTrue(self.reported(self.supporter))
        self.assertTrue(self.reported(self.teacher))

    def test_a_teachers_subject_rule_is_per_class(self):
        both = {"classes": [self.class_a1, self.class_a2]}
        maths = make_event(both, subject=self.maths)
        maths_lesson = make_event(both, class_subject=self.maths_a1)
        art = make_event(both, subject=self.art)
        maths_in_a2 = make_event({"classes": [self.class_a2]}, subject=self.maths)
        neither = make_event(both)
        self.assertEqual(self.reported(self.teacher), {maths, maths_lesson, neither})
        self.assertEqual(self.reported(self.colleague), {art, neither})
        self.assertEqual(self.reported(self.supporter), {maths, maths_lesson, art, neither})

        scope = self.of(self.teacher)
        self.assertEqual(scope.report_class_ids(maths), {self.class_a1.pk})
        self.assertEqual(scope.report_class_ids(maths_lesson), {self.class_a1.pk})
        self.assertEqual(scope.report_class_ids(neither), {self.class_a1.pk, self.class_a2.pk})
        self.assertEqual(scope.report_class_ids(maths_in_a2), {self.class_a1.pk})
        self.assertEqual(self.of(self.supporter).report_class_ids(art), {self.class_a1.pk})

    def test_a_lesson_handed_over_keeps_its_reports(self):
        event = make_event({"classes": [self.class_a1]}, class_subject=self.maths_a1)
        successor, assignment = self.make_teacher(self.branch_a)
        ClassSubject.objects.filter(pk=self.maths_a1.pk).update(is_active=False)
        make_class_subject(self.class_a1, self.maths, assignment)
        self.assertEqual(self.reported(self.teacher), set())
        self.assertEqual(self.reported(successor), {event})

    def test_only_supporters_get_acknowledgement_announcements(self):
        asks = make_announcement({"classes": [self.class_a1]}, requires_ack=True)
        make_announcement({"classes": [self.class_a1]})
        make_announcement({"classes": [self.class_a2]}, requires_ack=True)
        self.assertEqual(self.reported(self.supporter, Announcement), {asks})
        self.assertEqual(self.reported(self.teacher, Announcement), set())

    def test_no_classes_no_items(self):
        make_event()
        set_targets(make_event({}), {"classes": [self.class_a1]})
        self.assignment.status = "terminated"
        self.assignment.save()
        self.assertEqual(self.reported(self.teacher), set())
