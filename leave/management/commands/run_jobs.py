"""Run the background chores now: reminders, and the weekly backup if it is due (or --backup to force it)."""
from django.core.management.base import BaseCommand

from leave.jobs import run_due_jobs


class Command(BaseCommand):
    help = "Send due reminders and the weekly backup."

    def add_arguments(self, parser):
        parser.add_argument("--backup", action="store_true", help="Email a backup even if one was sent this week.")

    def handle(self, *args, **opts):
        result = run_due_jobs(force=opts["backup"])
        self.stdout.write(f"Reminders sent: {result['reminders']}. Backup emailed: {'yes' if result['backup'] else 'no'}.")
