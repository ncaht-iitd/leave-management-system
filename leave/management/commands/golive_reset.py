"""
Clear demo data before real use.

    python manage.py golive_reset --yes

Deletes every leave request, balance correction and email log entry, removes
the demo people (anyone with an @example.com address), and sets leave to be
credited from 1 January 2027. Holidays, leave types, settings text, email
wording and real people are kept.
"""
from datetime import date

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from leave.models import Adjustment, EmailLog, LeaveRequest, Person, Settings


class Command(BaseCommand):
    help = "Remove demo data and start leave credits from 1 January 2027."

    def add_arguments(self, parser):
        parser.add_argument("--yes", action="store_true", help="Confirm. Nothing happens without it.")
        parser.add_argument("--accrual-start", default="2027-01-01")
        parser.add_argument("--keep-demo-people", action="store_true")

    @transaction.atomic
    def handle(self, *args, **opts):
        if not opts["yes"]:
            raise CommandError("This deletes all leave requests. Run again with --yes to confirm.")
        requests = LeaveRequest.objects.count()
        LeaveRequest.objects.all().delete()
        Adjustment.objects.all().delete()
        EmailLog.objects.all().delete()
        removed = 0
        if not opts["keep_demo_people"]:
            demo = get_user_model().objects.filter(email__iendswith="@example.com")
            removed = demo.count()
            demo.delete()
        cfg = Settings.load()
        cfg.accrual_start = date.fromisoformat(opts["accrual_start"])
        cfg.last_backup_at = None
        cfg.save()
        self.stdout.write(self.style.SUCCESS(
            f"Removed {requests} requests and {removed} demo people. Leave is credited from {cfg.accrual_start:%d %b %Y}."
        ))
        orphans = Person.objects.filter(tracks_leave=True, approver__isnull=True)
        if orphans:
            names = ", ".join(p.full_name for p in orphans)
            self.stdout.write(self.style.WARNING(
                f"These people take leave but now have no approver: {names}. Set one in Manage › People "
                "(or untick “Takes leave here”)."
            ))
