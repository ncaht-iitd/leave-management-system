"""
The automatic first check every request goes through before it reaches an approver.

check_request() returns the problems it found, each as a sentence the employee
can read. An empty list means the request can go to the approver.
"""
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from django.utils import timezone

from . import balance as bal
from .models import LeaveRequest, LeaveType, Person, Settings

ACTIVE = [LeaveRequest.Status.PENDING, LeaveRequest.Status.APPROVED]


@dataclass
class CheckResult:
    days: Decimal = Decimal("0")
    is_late: bool = False
    problems: list = field(default_factory=list)

    @property
    def ok(self):
        return not self.problems


def _fmt(days: Decimal) -> str:
    days = Decimal(days).normalize()
    text = f"{days:f}"
    return f"{text} day" if days == 1 else f"{text} days"


def _overlaps(person: Person, start: date, end: date, session: str):
    """Pending or approved requests that clash with these dates."""
    clashes = []
    for other in person.requests.filter(status__in=ACTIVE, start_date__lte=end, end_date__gte=start):
        # Two half days on the same date only clash if they are the same half.
        both_half = session != LeaveRequest.Session.FULL and other.session != LeaveRequest.Session.FULL
        if both_half and other.session != session:
            continue
        clashes.append(other)
    return clashes


def check_request(
    person: Person,
    leave_type: LeaveType,
    start: date,
    end: date,
    session: str = LeaveRequest.Session.FULL,
    today: date = None,
    cfg: Settings = None,
) -> CheckResult:
    cfg = cfg or Settings.load()
    today = today or timezone.localdate()
    result = CheckResult()

    if session != LeaveRequest.Session.FULL:
        end = start

    if not person.tracks_leave:
        result.problems.append("Leave is not tracked for your account. Please contact the super-admin.")
        return result
    if not person.approver_id:
        result.problems.append("You have no approver assigned yet. Please contact the super-admin.")
        return result
    if end < start:
        result.problems.append("The end date is before the start date.")
        return result

    earliest = today - timedelta(days=cfg.backdate_limit_days)
    if start < earliest:
        result.problems.append(
            f"Leave can be applied for up to {cfg.backdate_limit_days} days after the fact. "
            f"The earliest start date allowed today is {earliest:%d %b %Y}."
        )
    if start < cfg.accrual_start:
        result.problems.append(f"The system only covers leave from {cfg.accrual_start:%d %b %Y} onwards.")

    result.days = bal.working_days(start, end, session, cfg)
    if result.days == 0:
        result.problems.append("Every selected day is a weekend or a holiday, so there is nothing to apply for.")

    clashes = _overlaps(person, start, end, session)
    if clashes:
        first = clashes[0]
        result.problems.append(
            f"These dates overlap with your {first.get_status_display().lower()} "
            f"{first.leave_type.name.lower()} leave on {first.period_label}."
        )

    if leave_type.deducts_balance and result.days > 0:
        b = bal.balance_for(person, today, cfg)
        if result.days > b.available:
            detail = f"You have {_fmt(b.available)} available"
            if b.pending:
                detail += f" ({_fmt(b.remaining)} remaining, of which {_fmt(b.pending)} is waiting for approval)"
            result.problems.append(
                f"Not enough leave balance. This request needs {_fmt(result.days)}. {detail}. "
                "Leave is credited on the 1st of each month, so you can save up and apply later."
            )

    result.is_late = start < today
    return result
