"""
Create (or update) the super-admin's account, with an employee profile.

    python manage.py setup_superadmin --id admin --email you@gmail.com --name "Your Name"

You are asked for a password. Use this once on the live site after the first deploy.
"""
import getpass
from datetime import date

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from leave.models import Person


class Command(BaseCommand):
    help = "Create or update the super-admin account."

    def add_arguments(self, parser):
        parser.add_argument("--id", required=True, help="Login ID")
        parser.add_argument("--email", required=True)
        parser.add_argument("--name", required=True)
        parser.add_argument("--joined", default=date.today().isoformat(), help="Joining date, YYYY-MM-DD")
        parser.add_argument("--password", help="Skip the prompt (avoid on shared machines).")

    def handle(self, *args, **opts):
        password = opts["password"] or getpass.getpass("Password for the super-admin: ")
        user_model = get_user_model()
        user = user_model.objects.filter(username=opts["id"]).first() or user_model(username=opts["id"])
        try:
            validate_password(password, user)
        except ValidationError as exc:
            raise CommandError(" ".join(exc.messages))
        user.email = opts["email"]
        user.is_superuser = user.is_staff = user.is_active = True
        user.set_password(password)
        user.save()
        Person.objects.update_or_create(
            user=user,
            defaults={
                "full_name": opts["name"],
                "joining_date": date.fromisoformat(opts["joined"]),
                "tracks_leave": False,
                "designation": "Super-admin",
            },
        )
        self.stdout.write(self.style.SUCCESS(
            f"Super-admin {opts['id']} is ready. To take leave in the system yourself, open Manage › People, "
            "tick “Takes leave here” on your profile and pick your approver."
        ))
