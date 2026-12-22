"""
Custom student groups as an audience target (Phase 2, D7, D8): one more
many-to-many on ``AudienceTargets`` and one more term in ``audience.py``.
"""

import re

import jdatetime
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from core.testing import make_academic_year
from online_classes import audience
from online_classes.models import Announcement, OnlineEvent, StudentGroup
from online_classes.testing import SchoolMixin, make_announcement, make_event, make_group
from student.models.student_enrollment import StudentEnrollment
from student.selectors import current_enrollment

from .test_admin import AdminBase, change

GROUP_ADD = reverse("admin:online_classes_studentgroup_add")
AUTOCOMPLETE = reverse("admin:autocomplete")


def group_change(pk):
    return reverse("admin:online_classes_studentgroup_change", args=[pk])


def members_url(pk):
    return reverse("admin:online_classes_studentgroup_members", args=[pk])


class GroupAudienceTests(SchoolMixin, TestCase):
    """The group term in both directions; ``visible_to`` and ``reached_enrollments`` must agree."""

    def setUp(self):
        self.make_school()
        self.students = [self.student_a1, self.student_a2, self.student_b1]
        # One group spanning two classes and two branches.
        self.group = make_group(self.branch_a, self.year, [self.student_a2, self.student_b1])

    def check(self, item, expected):
        reached = set(audience.reached_enrollments(item).values_list("student_id", flat=True))
        self.assertEqual(reached, {s.pk for s in expected})
        for student in self.students:
            seen = audience.visible_to(type(item).objects.filter(pk=item.pk), current_enrollment(student)).exists()
            self.assertEqual(seen, student in expected, student)

    def cases(self):
        inactive = make_group(self.branch_a, self.year, [self.student_a1], is_active=False)
        old_year = make_academic_year(start_date=jdatetime.date(1404, 7, 1), is_current=False)
        last_year = make_group(self.branch_a, old_year, [self.student_a1])
        return {
            "a group alone": ({"groups": [self.group]}, [self.student_a2, self.student_b1]),
            "a group plus a class": (
                {"groups": [self.group], "classes": [self.class_a1]}, self.students,
            ),
            "a group plus branch AND grade": (
                {"groups": [self.group], "branches": [self.branch_a], "grades": [self.grade_1]}, self.students,
            ),
            "exclusion beats a group": (
                {"groups": [self.group], "excluded_students": [self.student_b1]}, [self.student_a2],
            ),
            "an inactive group is nobody": ({"groups": [inactive]}, []),
            "last year's group is nobody": ({"groups": [last_year]}, []),
        }

    def test_events_and_announcements(self):
        for make in (make_event, make_announcement):
            for name, (targets, expected) in self.cases().items():
                with self.subTest(make.__name__, case=name):
                    self.check(make(targets, is_whole_school=False), expected)

    def test_a_member_who_left_receives_nothing(self):
        event = make_event({"groups": [self.group]}, is_whole_school=False)
        StudentEnrollment.objects.filter(student=self.student_b1).update(
            status=StudentEnrollment.EnrollmentStatus.WITHDRAWN
        )
        self.check(event, [self.student_a2])

    def test_membership_changes_take_effect_at_once(self):
        event = make_event({"groups": [self.group]}, is_whole_school=False)
        self.group.members.add(self.student_a1)
        self.check(event, self.students)
        self.group.is_active = False
        self.group.save()
        self.check(event, [])

    def test_breakdown_counts_group_members_per_class(self):
        event = make_event({"groups": [self.group]}, is_whole_school=False)
        counts = audience.breakdown(event)
        self.assertEqual(counts.total, 2)
        self.assertEqual({row.class_id: row.total for row in counts.classes}, {self.class_a2.pk: 1, self.class_b1.pk: 1})
        self.assertTrue(audience.has_targets(event))


class GroupBranchRuleTests(SchoolMixin, TestCase):
    def setUp(self):
        self.make_school()
        self.allowed = {self.branch_a.pk}
        self.own = make_group(self.branch_a, self.year, [self.student_a1])
        self.other = make_group(self.branch_b, self.year, [self.student_b1])

    def test_wholly_within_and_targets_problems_agree(self):
        for name, groups, expected in (
            ("own group", [self.own], True),
            ("another branch's group", [self.other], False),
            ("both", [self.own, self.other], False),
        ):
            with self.subTest(name):
                event = make_event({"groups": groups}, is_whole_school=False)
                within = audience.wholly_within(OnlineEvent.objects.filter(pk=event.pk), self.allowed).exists()
                problems = audience.targets_problems(
                    is_whole_school=False, branch_ids=[], grade_ids=[], class_ids=[], student_ids=[],
                    excluded_ids=[], group_ids=[g.pk for g in groups], allowed=self.allowed,
                )
                self.assertEqual(within, expected)
                self.assertEqual(not problems, expected)

    def test_touching_branches_follows_the_group_branch(self):
        own = make_event({"groups": [self.own]}, is_whole_school=False)
        other = make_event({"groups": [self.other]}, is_whole_school=False)
        found = set(audience.touching_branches(OnlineEvent.objects.all(), self.allowed).values_list("pk", flat=True))
        self.assertIn(own.pk, found)
        self.assertNotIn(other.pk, found)

    def test_touching_grade_follows_the_members(self):
        event = make_event({"groups": [self.own]}, is_whole_school=False)
        self.assertTrue(audience.touching_grade(OnlineEvent.objects.filter(pk=event.pk), self.grade_1.pk).exists())
        self.assertFalse(audience.touching_grade(OnlineEvent.objects.filter(pk=event.pk), self.grade_2.pk).exists())


class AudienceFormGroupTests(AdminBase, TestCase):
    def setUp(self):
        super().setUp()
        self.own = make_group(self.branch_a, self.year, [self.student_a1], name="المپیاد")
        self.other = make_group(self.branch_b, self.year, [self.student_b1], name="تقویتی")

    def test_groups_are_an_autocomplete_not_checkboxes(self):
        for url in (reverse("admin:online_classes_onlineevent_add"), reverse("admin:online_classes_announcement_add")):
            with self.subTest(url):
                html = self.client.get(url).content.decode()
                self.assertNotIn('type="checkbox" name="groups"', html)
                self.assertIn('name="groups"', html)
                self.assertIn(f'data-ajax--url="{AUTOCOMPLETE}"', html)

    def test_saving_an_event_with_a_group(self):
        response = self.client.post(
            reverse("admin:online_classes_onlineevent_add"), self.event_data(groups=[self.own.pk])
        )
        self.assertEqual(response.status_code, 302, getattr(response, "context", None) and response.context["adminform"].form.errors)
        event = OnlineEvent.objects.get()
        self.assertEqual(list(event.groups.all()), [self.own])

    def test_whole_school_with_a_group_is_refused(self):
        response = self.client.post(
            reverse("admin:online_classes_onlineevent_add"), self.event_data(is_whole_school="on", groups=[self.own.pk])
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("is_whole_school", response.context["adminform"].form.errors)

    def test_a_branch_admin_cannot_pick_another_branchs_group(self):
        self.branch_admin(self.branch_a)
        response = self.client.post(
            reverse("admin:online_classes_onlineevent_add"),
            self.event_data(groups=[self.own.pk, self.other.pk]),
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("groups", response.context["adminform"].form.errors)
        self.assertFalse(OnlineEvent.objects.exists())

    def test_a_branch_admin_with_their_own_group(self):
        self.branch_admin(self.branch_a)
        response = self.client.post(reverse("admin:online_classes_onlineevent_add"), self.event_data(groups=[self.own.pk]))
        self.assertEqual(response.status_code, 302)

    def test_the_group_autocomplete_is_scoped(self):
        inactive = make_group(self.branch_a, self.year, name="قدیمی", is_active=False)
        params = {"app_label": "online_classes", "model_name": "onlineevent", "field_name": "groups", "term": ""}

        def found():
            response = self.client.get(AUTOCOMPLETE, params)
            self.assertEqual(response.status_code, 200)
            return {int(item["id"]) for item in response.json()["results"]}

        self.assertEqual(found(), {self.own.pk, self.other.pk})
        self.assertNotIn(inactive.pk, found())
        self.branch_admin(self.branch_a)
        self.assertEqual(found(), {self.own.pk})

    def test_the_audience_column_names_the_groups(self):
        make_event({"groups": [self.own]}, is_whole_school=False)
        html = self.client.get(reverse("admin:online_classes_onlineevent_changelist")).content.decode()
        self.assertIn("گروه: المپیاد", html)

    def test_the_event_summary_counts_group_members(self):
        event = make_event({"groups": [self.own, self.other]}, is_whole_school=False)
        html = self.client.get(change(event.pk)).content.decode()
        self.assertIn("۲ دانش‌آموز مخاطب", html)


class GroupAdminTests(AdminBase, TestCase):
    def setUp(self):
        super().setUp()
        self.own = make_group(self.branch_a, self.year, [self.student_a1], name="المپیاد")
        self.other = make_group(self.branch_b, self.year, [self.student_b1], name="تقویتی")

    def data(self, **overrides):
        data = {"name": "گروه تازه", "branch": self.branch_a.pk, "academic_year": self.year.pk, "is_active": "on"}
        data.update(overrides)
        return data

    def test_add_a_group_with_members(self):
        response = self.client.post(GROUP_ADD, self.data(members=[self.student_a1.pk, self.student_a2.pk]))
        self.assertEqual(response.status_code, 302)
        group = StudentGroup.objects.get(name="گروه تازه")
        self.assertEqual(set(group.members.all()), {self.student_a1, self.student_a2})
        self.assertEqual(group.created_by, self.superuser)

    def test_a_new_member_must_be_in_the_groups_branch(self):
        response = self.client.post(GROUP_ADD, self.data(members=[self.student_a1.pk, self.student_b1.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertIn("members", response.context["adminform"].form.errors)

    def test_a_member_who_moved_stays_valid_and_is_marked(self):
        enrollment = self.student_a1.enrollments.get()
        enrollment.school_class = self.class_b1
        enrollment.save()
        response = self.client.post(group_change(self.own.pk), self.data(name="المپیاد", members=[self.student_a1.pk]))
        self.assertEqual(response.status_code, 302)
        html = self.client.get(members_url(self.own.pk)).content.decode()
        self.assertIn("خارج از شعبه‌ی گروه", html)

    def test_a_branch_admin_sees_and_changes_their_branchs_groups_only(self):
        self.branch_admin(self.branch_a)
        listing = self.client.get(reverse("admin:online_classes_studentgroup_changelist")).content.decode()
        self.assertIn("المپیاد", listing)
        self.assertNotIn("تقویتی", listing)
        self.assertEqual(self.client.get(group_change(self.other.pk)).status_code, 302)  # Django: not found -> index
        self.assertEqual(self.client.get(members_url(self.other.pk)).status_code, 404)
        response = self.client.post(GROUP_ADD, self.data(branch=self.branch_b.pk))
        self.assertEqual(response.status_code, 200)
        self.assertIn("branch", response.context["adminform"].form.errors)

    def test_a_forged_member_id_is_refused(self):
        self.branch_admin(self.branch_a)
        response = self.client.post(group_change(self.own.pk), self.data(name="المپیاد", members=[self.student_b1.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertIn("members", response.context["adminform"].form.errors)

    def test_groups_are_never_deleted(self):
        self.assertEqual(self.client.get(reverse("admin:online_classes_studentgroup_delete", args=[self.own.pk])).status_code, 403)

    def test_the_members_picker_is_the_scoped_student_autocomplete(self):
        html = self.client.get(group_change(self.own.pk)).content.decode()
        self.assertNotIn('type="checkbox" name="members"', html)
        self.assertIn(f'data-ajax--url="{reverse("admin:online_classes_student_autocomplete")}"', html)
        select = re.search(r'<select name="members".*?</select>', html, re.S).group(0)
        self.assertEqual(re.findall(r'<option value="(\d+)"', select), [str(self.student_a1.pk)])
        self.assertIn("۱ عضو", html)
        picker = self.client.get(reverse("admin:online_classes_student_autocomplete"), {
            "app_label": "online_classes", "model_name": "studentgroup", "field_name": "members", "term": "",
        })
        self.assertEqual(picker.status_code, 200)

    def _measure(self):
        pages = (group_change(self.own.pk), GROUP_ADD, members_url(self.own.pk))
        for url in pages:
            self.client.get(url)
        sizes, counts = [], []
        for url in pages:
            with CaptureQueriesContext(connection) as captured:
                response = self.client.get(url)
            self.assertEqual(response.status_code, 200)
            sizes.append(len(response.content))
            counts.append(len(captured))
        return sizes, counts

    def test_page_size_and_queries_do_not_grow_with_the_number_of_students(self):
        sizes, counts = self._measure()
        for school_class in (self.class_a1, self.class_a2, self.class_b1):
            for _ in range(15):
                self.enrol(school_class)
        more_sizes, more_counts = self._measure()
        self.assertEqual(more_counts, counts)
        for before, after in zip(sizes, more_sizes):
            self.assertLess(abs(after - before), 100)

    def test_the_members_page_is_paginated_and_searchable(self):
        for _ in range(3):
            self.own.members.add(self.enrol(self.class_a1))
        html = self.client.get(members_url(self.own.pk), {"q": self.student_a1.student_code}).content.decode()
        self.assertIn("۱ نتیجه", html)
