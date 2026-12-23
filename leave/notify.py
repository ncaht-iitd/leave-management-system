"""
Everything the system tells people goes through this file.

Phase 1 sends email only. To add another channel later (a Telegram bot, the
Phase 2 phone app), add a sender to CHANNELS; the leave logic never changes.
"""
import logging

from django.conf import settings as django_settings
from django.core import signing
from django.core.mail import EmailMultiAlternatives
from django.template import Context, Template
from django.urls import reverse

from .email_html import text_to_html
from .models import EmailLog, EmailTemplate, LeaveRequest

logger = logging.getLogger("leave")

TOKEN_SALT = "leave-decision"
TOKEN_MAX_AGE = 60 * 60 * 24 * 30  # links in emails stop working after 30 days


# --- Links that let an approver decide without logging in --------------------

def decision_token(req: LeaveRequest) -> str:
    return signing.dumps({"r": req.pk, "a": req.approver_id}, salt=TOKEN_SALT)


def read_decision_token(token: str):
    """Returns (request id, approver id) or raises signing.BadSignature."""
    data = signing.loads(token, salt=TOKEN_SALT, max_age=TOKEN_MAX_AGE)
    return data["r"], data["a"]


def decision_links(req: LeaveRequest) -> dict:
    token = decision_token(req)
    base = django_settings.SITE_URL
    return {
        "approve_link": base + reverse("decide_by_email", args=[token, "approve"]),
        "reject_link": base + reverse("decide_by_email", args=[token, "reject"]),
    }


# --- Rendering and sending ---------------------------------------------------

def render(key: str, context: dict):
    tpl = EmailTemplate.objects.filter(key=key).first()
    if tpl is None:
        from .email_defaults import DEFAULTS

        default = DEFAULTS[key]
        subject_src, body_src = default["subject"], default["body"]
    else:
        subject_src, body_src = tpl.subject, tpl.body
    ctx = Context(context, autoescape=False)
    subject = " ".join(Template(subject_src).render(ctx).split())
    body = Template(body_src).render(ctx).strip() + "\n"
    return subject, body


def send_email(to, kind: str, subject: str, body: str, attachments=None, html: str = None) -> bool:
    """Send one email (plain text, plus an HTML version if given), record it in the log, never raise."""
    recipients = [addr for addr in ([to] if isinstance(to, str) else to) if addr]
    # Demo accounts use @example.com addresses: don't send to them (it would only bounce).
    demo = [r for r in recipients if r.lower().endswith(("@example.com", "@example.org"))]
    recipients = [r for r in recipients if r not in demo]
    if demo and not recipients:
        EmailLog.objects.create(to=", ".join(demo)[:400], subject=subject[:250], kind=kind, ok=True,
                                error="Not sent: demo address.")
        return True
    if not recipients:
        EmailLog.objects.create(to="(nobody)", subject=subject[:250], kind=kind, ok=False, error="No email address on file.")
        return False
    try:
        message = EmailMultiAlternatives(subject, body, django_settings.DEFAULT_FROM_EMAIL, recipients)
        if html:
            message.attach_alternative(html, "text/html")
        for name, content, mimetype in attachments or []:
            message.attach(name, content, mimetype)
        message.send(fail_silently=False)
    except Exception as exc:  # any failure is logged and shown on the status page
        logger.warning("Email %s to %s failed: %s", kind, recipients, exc)
        EmailLog.objects.create(to=", ".join(recipients)[:400], subject=subject[:250], kind=kind, ok=False, error=str(exc)[:2000])
        return False
    EmailLog.objects.create(to=", ".join(recipients)[:400], subject=subject[:250], kind=kind, ok=True)
    return True


def email_channel(to, kind, context, attachments=None):
    subject, body = render(kind, context)
    return send_email(to, kind, subject, body, attachments, html=text_to_html(body, context))


CHANNELS = [email_channel]


def notify(to, kind, context, attachments=None):
    for channel in CHANNELS:
        channel(to, kind, context, attachments)


# --- The messages ------------------------------------------------------------

def _request_context(req: LeaveRequest) -> dict:
    from . import balance as bal

    b = bal.balance_for(req.person)
    days = f"{req.days.normalize():f}"
    flags = []
    if req.is_emergency:
        flags.append("EMERGENCY")
    if req.is_late:
        flags.append("APPLIED AFTER THE LEAVE STARTED")
    return {
        "organisation": _org(),
        "employee_name": req.person.full_name,
        "employee_id": req.person.employee_id,
        "approver_name": req.approver.full_name if req.approver else "",
        "leave_type": req.leave_type.name,
        "dates": req.period_label,
        "days": days,
        "justification": req.justification,
        "flags": " · ".join(flags),
        "balance_remaining": f"{b.remaining.normalize():f}",
        "balance_after": f"{(b.remaining - req.days).normalize():f}",
        "deducts": req.leave_type.deducts_balance,
        "decision_note": req.decision_note,
        "status": req.get_status_display(),
        "dashboard_link": django_settings.SITE_URL + reverse("dashboard"),
        "approvals_link": django_settings.SITE_URL + reverse("approvals"),
    }


def _org():
    from .models import Settings

    return Settings.load().organisation_name


def new_request(req: LeaveRequest):
    ctx = _request_context(req) | decision_links(req)
    notify(req.approver.email if req.approver else None, "new_request", ctx)


def reminder(req: LeaveRequest):
    ctx = _request_context(req) | decision_links(req)
    notify(req.approver.email if req.approver else None, "reminder", ctx)


def decision(req: LeaveRequest):
    notify(req.person.email, "decision", _request_context(req))


def cancelled(req: LeaveRequest):
    notify(req.approver.email if req.approver else None, "cancelled", _request_context(req))
