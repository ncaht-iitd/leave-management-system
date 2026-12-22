"""
Leave arithmetic: counting working days and working out balances.

Balances are never stored. They are calculated from the records every time,
so nothing depends on a monthly job running and a day of downtime cannot
lose anyone's credit.

    balance = opening balance
            + monthly credits earned up to today
            + corrections
            - approved leave that deducts from the balance
"""
import calendar
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.db.models import Sum
from django.utils import timezone

from .models import Adjustment, Holiday, LeaveRequest, Person, Settings

HALF = Decimal("0.5")
ZERO = Decimal("0")


def round_half(value: Decimal) -> Decimal:
    """Round to the nearest 0.5 day."""
    return (Decimal(value) * 2).quantize(Decimal("1"), rounding=ROUND_HALF_UP) / 2


def holidays_between(start: date, end: date) -> set:
    return set(Holiday.objects.filter(date__gte=start, date__lte=end).values_list("date", flat=True))


def working_days(start: date, end: date, session: str = LeaveRequest.Session.FULL, cfg: Settings = None) -> Decimal:
    """Number of working days in a request. Weekends and holidays are not counted."""
    cfg = cfg or Settings.load()
    if end < start:
        return ZERO
    off_weekdays = cfg.weekend_set
    holidays = holidays_between(start, end)
    count = 0
    day = start
    while day <= end:
        if day.weekday() not in off_weekdays and day not in holidays:
            count += 1
        day += timedelta(days=1)
    if session != LeaveRequest.Session.FULL:
        return HALF if count else ZERO
    return Decimal(count)


def is_working_day(day: date, cfg: Settings = None) -> bool:
    return working_days(day, day, cfg=cfg) > 0


def _months_from(first: date, last: date):
    """Yield the 1st of every month from first's month to last's month inclusive."""
    y, m = first.year, first.month
    while (y, m) <= (last.year, last.month):
        yield date(y, m, 1)
        m += 1
        if m == 13:
            y, m = y + 1, 1


def credited(person: Person, as_of: date, cfg: Settings = None) -> Decimal:
    """Monthly credits earned up to and including as_of's month."""
    cfg = cfg or Settings.load()
    start = max(cfg.accrual_start.replace(day=1), person.joining_date.replace(day=1))
    if as_of < start:
        return ZERO
    total = ZERO
    for month_start in _months_from(start, as_of):
        credit = cfg.monthly_credit
        # Someone who joins after the 1st gets a pro-rated share for that month.
        if (
            month_start.year == person.joining_date.year
            and month_start.month == person.joining_date.month
            and person.joining_date.day > 1
            and person.joining_date >= cfg.accrual_start
        ):
            days_in_month = calendar.monthrange(month_start.year, month_start.month)[1]
            days_left = days_in_month - person.joining_date.day + 1
            credit = round_half(cfg.monthly_credit * days_left / days_in_month)
        total += credit
    return total


def _sum_days(qs) -> Decimal:
    return qs.aggregate(total=Sum("days"))["total"] or ZERO


@dataclass
class Balance:
    opening: Decimal
    credited: Decimal
    adjustments: Decimal
    used: Decimal
    pending: Decimal

    @property
    def total(self) -> Decimal:
        """Everything this person has been given so far."""
        return self.opening + self.credited + self.adjustments

    @property
    def remaining(self) -> Decimal:
        """What is left after approved leave."""
        return self.total - self.used

    @property
    def available(self) -> Decimal:
        """What can still be applied for: remaining minus requests waiting for a decision."""
        return self.remaining - self.pending


def balance_for(person: Person, as_of: date = None, cfg: Settings = None) -> Balance:
    cfg = cfg or Settings.load()
    as_of = as_of or timezone.localdate()
    deducting = person.requests.filter(leave_type__deducts_balance=True)
    return Balance(
        opening=person.opening_balance,
        credited=credited(person, as_of, cfg),
        adjustments=_sum_days(Adjustment.objects.filter(person=person, effective_date__lte=as_of)),
        used=_sum_days(deducting.filter(status=LeaveRequest.Status.APPROVED)),
        pending=_sum_days(deducting.filter(status=LeaveRequest.Status.PENDING)),
    )


def balance_at_end_of(person: Person, end: date, cfg: Settings = None) -> Decimal:
    """Remaining balance as it stood at the end of a given date (for reports)."""
    cfg = cfg or Settings.load()
    used = _sum_days(
        person.requests.filter(
            leave_type__deducts_balance=True, status=LeaveRequest.Status.APPROVED, start_date__lte=end
        )
    )
    adjustments = _sum_days(Adjustment.objects.filter(person=person, effective_date__lte=end))
    return person.opening_balance + credited(person, end, cfg) + adjustments - used
