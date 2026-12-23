"""
The students an item reaches, as a searchable, paginated list with a report on
who opened an event's link (D14) or acknowledged a banner (D15), and its Excel
export. The admin's «دانش‌آموزان مخاطب» page and the panels' pages (Phase 2,
Part B) are this one list with a different scope; each page decides who may
open it and what a line links to.
"""

from dataclasses import dataclass
from io import BytesIO

from django.core.paginator import Paginator
from django.db.models import Q
from django.http import HttpResponse
from django.utils.http import urlencode
from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from core.spreadsheet import normalize
from core.templatetags.jalali_tags import fa_digits, jalali_date, jalali_datetime

from . import audience
from .import_template import write_text_cell
from .models import AnnouncementAck, OnlineEvent, OnlineEventAccess, OnlineEventOpen

STUDENTS_PER_PAGE = 100
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@dataclass
class Tracking:
    """
    A per-student report on an item's audience (Phase 2, D14, D15): who opened
    an event's link, who acknowledged a banner.
    """

    rows: object                 # the item's rows: a queryset with ``student``
    done_label: str              # «باز کرده»
    not_done_label: str          # «باز نکرده»
    fields: tuple                # ((field, column label), ...): first is set on every row
    note: str = ""
    slug: str = "opens"

    @property
    def field_names(self):
        return tuple(name for name, _ in self.fields)


def event_tracking(event):
    """Who opened the event's link; ``None`` for an information-only event, which has none."""

    if event.access_mode == OnlineEvent.AccessMode.INFO:
        return None
    return Tracking(
        rows=OnlineEventOpen.objects.filter(event=event),
        done_label="باز کرده",
        not_done_label="باز نکرده",
        fields=(("first_opened_at", "اولین باز کردن"), ("last_opened_at", "آخرین باز کردن"), ("count", "تعداد")),
        note="باز کردن لینک به معنی حضور در کلاس نیست.",
    )


def announcement_tracking(announcement):
    """Who pressed «متوجه شدم»; ``None`` when the banner doesn't ask for it."""

    if not announcement.requires_ack:
        return None
    return Tracking(
        rows=AnnouncementAck.objects.filter(announcement=announcement),
        done_label="تأیید کرده",
        not_done_label="تأیید نکرده",
        fields=(("acknowledged_at", "زمان تأیید"),),
        slug="acks",
    )


def stored_summary(row):
    """What an access row holds, by name only («لینک، رمز»), never a value; a cleared one says when it was."""

    if row.is_cleared:
        return f"داشت؛ در {jalali_date(row.cleared_at)} پاک شد"
    names = [
        ("لینک", row.url_encrypted),
        ("نام کاربری", row.username),
        ("رمز", row.password_encrypted),
        ("کد", row.access_code_encrypted),
    ]
    return "، ".join(label for label, value in names if value) or "—"


def tracked_cell(value):
    if value is None:
        return ""
    if isinstance(value, int):
        return fa_digits(value)
    return jalali_datetime(value)


class StudentList:
    """
    ``item``'s students in ``branch_ids`` and ``class_ids`` (``None``: no limit),
    filtered by the page's GET ``params``: ``q``, ``class``, ``access``,
    ``tracked`` and ``p``. Every query and count stays inside the scope.
    ``event`` (a personal event or series) adds the access row of each student;
    ``national_code`` allows searching and exporting it. ``keep``: the page's
    own GET values (not filters), carried through its links and filter form.
    """

    def __init__(self, item, params, *, event=None, tracking=None, branch_ids=None, class_ids=None,
                 national_code=True, keep=None):
        self.item, self.event, self.tracking = item, event, tracking
        self.national_code = national_code
        self.keep = keep or {}
        tracked = tracking.rows if tracking else None
        self.counts = audience.breakdown(item, branch_ids, event, tracked=tracked, class_ids=class_ids)
        enrollments = audience.students(
            item, branch_ids, event, tracked=tracked, tracked_fields=tracking.field_names if tracking else (),
            class_ids=class_ids,
        ).select_related("student__user", "school_class__grade", "school_class__branch")

        self.query = normalize(params.get("q", ""))
        for bit in self.query.split():
            found = (
                Q(student__user__first_name__icontains=bit)
                | Q(student__user__last_name__icontains=bit)
                | Q(student__student_code__icontains=bit)
            )
            if national_code:
                found |= Q(student__user__national_code__icontains=bit)
            enrollments = enrollments.filter(found)
        self.class_id = params.get("class", "")
        if self.class_id.isdigit() and int(self.class_id) in {row.class_id for row in self.counts.classes}:
            enrollments = enrollments.filter(school_class_id=int(self.class_id))
        else:
            self.class_id = ""
        self.access_filter = params.get("access", "") if event is not None else ""
        if self.access_filter == "with":
            enrollments = enrollments.filter(access_id__isnull=False)
        elif self.access_filter == "without":
            enrollments = enrollments.filter(access_id__isnull=True)
        else:
            self.access_filter = ""
        self.tracked_filter = params.get("tracked", "") if tracking else ""
        if self.tracked_filter in ("done", "not"):
            first = f"tracked_{tracking.field_names[0]}"
            enrollments = enrollments.filter(**{f"{first}__isnull": self.tracked_filter == "not"})
        else:
            self.tracked_filter = ""
        self.enrollments = enrollments
        self.page_number = params.get("p")

    @property
    def filters(self):
        pairs = (
            ("q", self.query), ("class", self.class_id), ("access", self.access_filter),
            ("tracked", self.tracked_filter),
        )
        return {key: value for key, value in pairs if value}

    def context(self, row_url=None, add_url=None):
        """
        The page's template values. ``row_url(row)`` and ``add_url(enrollment)``
        give a line's links; a missing function means no link.
        """

        page = Paginator(self.enrollments, STUDENTS_PER_PAGE).get_page(self.page_number)
        rows_by_id = {}
        if self.event is not None:
            ids = [enrollment.access_id for enrollment in page if enrollment.access_id]
            rows_by_id = OnlineEventAccess.objects.in_bulk(ids)

        lines = []
        for enrollment in page:
            row = rows_by_id.get(getattr(enrollment, "access_id", None))
            line = {"enrollment": enrollment, "row": row, "stored": stored_summary(row) if row else ""}
            if self.tracking:
                line["tracked"] = [
                    tracked_cell(getattr(enrollment, f"tracked_{name}")) for name in self.tracking.field_names
                ]
                line["tracked_cells"] = [
                    (label, value) for (_, label), value in zip(self.tracking.fields, line["tracked"])
                ]
            if row is not None and row_url:
                line["row_url"] = row_url(row)
            elif self.event is not None and row is None and add_url:
                line["add_url"] = add_url(enrollment)
            lines.append(line)

        def page_url(number):
            return "?" + urlencode({**self.keep, **self.filters, "p": number})

        return {
            "item": self.item,
            "event": self.event,
            "counts": self.counts,
            "lines": lines,
            "page": page,
            "previous_url": page_url(page.previous_page_number()) if page.has_previous() else "",
            "next_url": page_url(page.next_page_number()) if page.has_next() else "",
            "query": self.query,
            "class_id": self.class_id,
            "access_filter": self.access_filter,
            "tracking": self.tracking,
            "tracked_filter": self.tracked_filter,
            "export_url": "?" + urlencode({**self.keep, **self.filters, "export": "xlsx"}) if self.tracking else "",
            "keep": self.keep,
            "reset_url": "?" + urlencode(self.keep),
        }

    def export(self):
        """«خروجی اکسل»: the current filters, every page; names and codes only as text cells."""

        workbook = Workbook()
        sheet = workbook.active
        sheet.title = self.tracking.done_label
        sheet.sheet_view.rightToLeft = True
        header = ["نام دانش‌آموز", "کد دانش‌آموزی", *(["کد ملی"] if self.national_code else []), "کلاس"]
        header += [label for _, label in self.tracking.fields]
        for column, title in enumerate(header, start=1):
            sheet.cell(row=1, column=column, value=title).font = Font(bold=True)
            sheet.column_dimensions[get_column_letter(column)].width = 22
        for number, enrollment in enumerate(self.enrollments.iterator(chunk_size=500), start=2):
            student, school_class = enrollment.student, enrollment.school_class
            cells = [
                student.user.get_full_name(), student.student_code or "",
                *([student.user.national_code or ""] if self.national_code else []),
                f"{school_class.grade.name} {school_class.section} · {school_class.branch.name}",
                *[tracked_cell(getattr(enrollment, f"tracked_{name}")) for name in self.tracking.field_names],
            ]
            for column, value in enumerate(cells, start=1):
                write_text_cell(sheet, number, column, value)
        if self.tracking.note:
            sheet.cell(row=sheet.max_row + 2, column=1, value=self.tracking.note)
        buffer = BytesIO()
        workbook.save(buffer)
        name = f"online-{self.tracking.slug}-{self.item._meta.model_name}-{self.item.pk}.xlsx"
        return xlsx_response(buffer.getvalue(), name)


def xlsx_response(content, filename):
    response = HttpResponse(content, content_type=XLSX)
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response
