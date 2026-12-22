"""Excel report: one summary row per person, plus every request in the period."""
import io
from datetime import date
from decimal import Decimal

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from django.utils.timezone import localtime

from . import balance as bal
from .models import LeaveRequest, LeaveType, Person, Settings

HEADER_FILL = PatternFill("solid", fgColor="E8EEF7")


def _style_header(ws, widths):
    for col, width in enumerate(widths, start=1):
        cell = ws.cell(row=1, column=col)
        cell.font = Font(bold=True)
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(vertical="center", wrap_text=True)
        ws.column_dimensions[get_column_letter(col)].width = width
    ws.freeze_panes = "A2"


def _days_in_period(person, leave_type, start, end):
    """Approved days of one type for leave that starts inside the period."""
    qs = person.requests.filter(
        leave_type=leave_type, status=LeaveRequest.Status.APPROVED, start_date__gte=start, start_date__lte=end
    )
    return sum((r.days for r in qs), Decimal("0"))


def build_report(start: date, end: date) -> bytes:
    cfg = Settings.load()
    types = list(LeaveType.objects.all())
    people = Person.objects.filter(tracks_leave=True).select_related("user", "approver").order_by("full_name")

    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    headers = ["Employee ID", "Name", "Approver", "Opening balance on start date", "Credited in period"]
    headers += [f"{t.name} days taken" for t in types]
    headers += ["Closing balance on end date"]
    ws.append(headers)
    _style_header(ws, [14, 26, 22, 16, 14] + [14] * len(types) + [16])

    day_before = date.fromordinal(start.toordinal() - 1)
    for p in people:
        opening = bal.balance_at_end_of(p, day_before, cfg)
        credited = bal.credited(p, end, cfg) - bal.credited(p, day_before, cfg)
        row = [p.employee_id, p.full_name, p.approver.full_name if p.approver else "", float(opening), float(credited)]
        row += [float(_days_in_period(p, t, start, end)) for t in types]
        row += [float(bal.balance_at_end_of(p, end, cfg))]
        ws.append(row)

    ws2 = wb.create_sheet("Requests")
    ws2.append(
        ["Employee ID", "Name", "Type", "Start", "End", "Session", "Working days", "Status",
         "Emergency", "Applied late", "Applied on", "Decided on", "Decided via", "Justification", "Approver note"]
    )
    _style_header(ws2, [14, 24, 14, 12, 12, 20, 12, 12, 11, 11, 18, 18, 14, 50, 40])
    requests = (
        LeaveRequest.objects.filter(start_date__lte=end, end_date__gte=start)
        .select_related("person__user", "leave_type")
        .order_by("start_date", "person__full_name")
    )
    for r in requests:
        ws2.append([
            r.person.employee_id, r.person.full_name, r.leave_type.name, r.start_date, r.end_date,
            r.get_session_display(), float(r.days), r.get_status_display(),
            "Yes" if r.is_emergency else "", "Yes" if r.is_late else "",
            localtime(r.created_at).strftime("%d %b %Y %H:%M"),
            localtime(r.decided_at).strftime("%d %b %Y %H:%M") if r.decided_at else "",
            r.decided_via, r.justification, r.decision_note,
        ])
    for row in ws2.iter_rows(min_row=2, min_col=4, max_col=5):
        for cell in row:
            cell.number_format = "DD MMM YYYY"

    note = wb.create_sheet("About")
    note.append(["Leave report", f"{start:%d %b %Y} to {end:%d %b %Y}"])
    note.append(["Organisation", cfg.organisation_name])
    note.append(["Days taken", "Counted for approved leave that starts inside the period."])
    note.append(["Balances", "Regular leave only. On-duty and special leave are not deducted."])
    note.column_dimensions["A"].width = 16
    note.column_dimensions["B"].width = 70

    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()
