"""
Background chores: reminder emails and the weekly backup.

There is no separate scheduler to keep alive. The uptime monitor visits
/health/ every 5 minutes; at most once an hour that visit also runs these
chores. If the site was asleep or down, the chores simply run on the next visit.
"""
import io
import logging
import threading
import time
from datetime import timedelta

from django.conf import settings as django_settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.utils import timezone

from . import notify
from .models import EmailLog, LeaveRequest, Settings
from .reports import build_report

logger = logging.getLogger("leave")

JOB_INTERVAL_SECONDS = 60 * 60
BACKUP_EVERY = timedelta(days=7)

_state = {"last_check": 0.0, "status": None}
_lock = threading.Lock()


def send_reminders(cfg: Settings) -> int:
    cutoff = timezone.now() - timedelta(days=cfg.reminder_after_days)
    due = LeaveRequest.objects.filter(
        status=LeaveRequest.Status.PENDING, created_at__lte=cutoff, reminder_sent_at__isnull=True
    ).select_related("person__user", "approver__user", "leave_type")
    count = 0
    for req in due:
        notify.reminder(req)
        req.reminder_sent_at = timezone.now()
        req.save(update_fields=["reminder_sent_at"])
        count += 1
    return count


def backup_recipients():
    recipients = [django_settings.DEVELOPER_EMAIL]
    recipients += list(get_user_model().objects.filter(is_superuser=True, is_active=True).values_list("email", flat=True))
    return sorted({r for r in recipients if r})


def make_backup():
    """A full data export (restore with `manage.py loaddata`) plus this year's Excel report."""
    data = io.StringIO()
    call_command(
        "dumpdata", "auth.user", "leave", "--indent", "1",
        "--exclude", "leave.emaillog", stdout=data,
    )
    today = timezone.localdate()
    report = build_report(today.replace(month=1, day=1), today)
    stamp = today.strftime("%Y-%m-%d")
    return [
        (f"leave-backup-{stamp}.json", data.getvalue(), "application/json"),
        (f"leave-report-{stamp}.xlsx", report, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    ]


def send_backup(cfg: Settings) -> bool:
    recipients = backup_recipients()
    if not recipients:
        logger.warning("Weekly backup skipped: no super-admin email or DEVELOPER_EMAIL set.")
        return False
    attachments = make_backup()
    ok = notify.send_email(
        recipients,
        "backup",
        f"{cfg.organisation_name} leave system: weekly backup {timezone.localdate():%d %b %Y}",
        "Attached are this week's backup of the leave system and a year-to-date report.\n\n"
        "Keep these emails. To restore the data into a fresh database, see “Restoring a backup” in README.md.\n"
        "The backup contains password hashes (not passwords); do not forward it.\n",
        attachments,
    )
    if ok:
        cfg.last_backup_at = timezone.now()
        cfg.save(update_fields=["last_backup_at"])
    return ok


def run_due_jobs(force: bool = False) -> dict:
    cfg = Settings.load()
    result = {"reminders": send_reminders(cfg), "backup": False}
    if force or cfg.last_backup_at is None or timezone.now() - cfg.last_backup_at >= BACKUP_EVERY:
        result["backup"] = send_backup(cfg)
    cfg.last_jobs_run_at = timezone.now()
    cfg.save(update_fields=["last_jobs_run_at"])
    return result


def email_health() -> dict:
    """Whether the most recent email worked. Used by /health/ and the status page."""
    last = EmailLog.objects.order_by("-created_at").first()
    last_ok = EmailLog.objects.filter(ok=True).order_by("-created_at").first()
    failing = bool(last and not last.ok)
    return {
        "failing": failing,
        "last": last,
        "last_ok": last_ok,
        "recent_failures": EmailLog.objects.filter(ok=False, created_at__gte=timezone.now() - timedelta(days=7)).count(),
    }


def health_check() -> dict:
    """
    Cheap enough to run every 5 minutes: only touches the database once an hour,
    so the free database can go to sleep between checks.
    """
    with _lock:
        if time.time() - _state["last_check"] < JOB_INTERVAL_SECONDS:
            return _state["status"] or {"ok": True, "email": "ok", "detail": "check in progress"}
        _state["last_check"] = time.time()
    status = {"ok": True, "email": "ok", "detail": ""}
    try:
        run_due_jobs()
        if email_health()["failing"]:
            status.update(ok=False, email="failing", detail="The last email could not be sent.")
    except Exception as exc:  # database down, etc.
        logger.exception("Health check failed")
        status.update(ok=False, email="unknown", detail=f"Health check error: {exc}")
    with _lock:
        _state["status"] = status
    return status
