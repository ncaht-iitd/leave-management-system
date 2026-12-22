"""
The actions people take: apply, approve or reject, withdraw, cancel.
Views and the Manage panel call these, so the rules live in one place.
"""
from django.db import transaction
from django.utils import timezone

from . import notify
from .models import LeaveRequest
from .rules import check_request


class ActionError(Exception):
    """Raised with a sentence the person can read."""


@transaction.atomic
def apply(person, leave_type, start, end, session, justification, is_emergency):
    if session != LeaveRequest.Session.FULL:
        end = start
    result = check_request(person, leave_type, start, end, session)
    if not result.ok:
        return None, result
    req = LeaveRequest.objects.create(
        person=person,
        leave_type=leave_type,
        start_date=start,
        end_date=end,
        session=session,
        days=result.days,
        justification=justification.strip(),
        is_emergency=is_emergency,
        is_late=result.is_late,
        approver=person.approver,
    )
    transaction.on_commit(lambda: notify.new_request(req))
    return req, result


def can_decide(user, req) -> bool:
    """The assigned approver or a super-admin may decide; nobody decides their own leave."""
    person = getattr(user, "person", None)
    if person and person.pk == req.person_id:
        return False
    if user.is_superuser:
        return True
    return bool(person and person.is_approver and req.approver_id == person.pk)


@transaction.atomic
def decide(req, approve: bool, user=None, via="dashboard", note=""):
    req = LeaveRequest.objects.select_for_update().get(pk=req.pk)
    if req.status != LeaveRequest.Status.PENDING:
        raise ActionError(f"This request has already been {req.get_status_display().lower()}.")
    if user is not None and not can_decide(user, req):
        raise ActionError("You are not the approver for this request.")
    req.status = LeaveRequest.Status.APPROVED if approve else LeaveRequest.Status.REJECTED
    req.decided_at = timezone.now()
    req.decided_by = user if (user and user.is_authenticated) else (req.approver.user if req.approver else None)
    req.decided_via = via
    req.decision_note = (note or "").strip()
    req.save()
    transaction.on_commit(lambda: notify.decision(req))
    return req


@transaction.atomic
def withdraw(req, person):
    req = LeaveRequest.objects.select_for_update().get(pk=req.pk)
    if req.person_id != person.pk:
        raise ActionError("You can only withdraw your own requests.")
    if not req.can_withdraw:
        raise ActionError("Only a pending request can be withdrawn.")
    req.status = LeaveRequest.Status.WITHDRAWN
    req.closed_at = timezone.now()
    req.save()
    return req


@transaction.atomic
def cancel(req, person):
    req = LeaveRequest.objects.select_for_update().get(pk=req.pk)
    if req.person_id != person.pk:
        raise ActionError("You can only cancel your own leave.")
    if not req.can_cancel:
        raise ActionError("Only approved leave that has not started yet can be cancelled.")
    req.status = LeaveRequest.Status.CANCELLED
    req.closed_at = timezone.now()
    req.save()
    transaction.on_commit(lambda: notify.cancelled(req))
    return req
