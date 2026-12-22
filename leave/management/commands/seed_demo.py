"""
Fill the system with dummy people and a few sample requests, for a demo.

    python manage.py seed_demo --admin-email you@gmail.com

Everyone gets the same demo password (printed at the end). Leave is credited
from 1 October 2026 so balances are not zero during a demo in December;
`python manage.py golive_reset` clears all of this before real use.
"""
from datetime import date, timedelta

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.utils import timezone

from leave import notify, services
from leave.balance import is_working_day
from leave.models import LeaveRequest, LeaveType, Person, Settings

User = get_user_model()

DEMO_PASSWORD = "LeaveDemo#2026"

APPROVERS = [
    ("PI001", "Prof. Asha Verma", "Principal Investigator", "asha.verma@example.com"),
    ("PI002", "Prof. Rohan Mehta", "Co-Principal Investigator", "rohan.mehta@example.com"),
]
# login id, name, designation, email, joined, contract, approver index
EMPLOYEES = [
    ("EMP001", "Priya Nair", "Project Scientist", "priya.nair@example.com", date(2025, 7, 1), "3 years (till 30 Jun 2028)", 0),
    ("EMP002", "Arjun Singh", "Junior Research Fellow", "arjun.singh@example.com", date(2026, 1, 5), "2 years (till 4 Jan 2028)", 0),
    ("EMP003", "Meera Iyer", "Senior Research Fellow", "meera.iyer@example.com", date(2024, 8, 1), "3 years (till 31 Jul 2027)", 0),
    ("EMP004", "Kabir Das", "Research Associate", "kabir.das@example.com", date(2025, 11, 17), "1 year, renewable", 1),
    ("EMP005", "Sana Qureshi", "Project Assistant", "sana.qureshi@example.com", date(2026, 3, 2), "1 year (till 1 Mar 2027)", 1),
    ("EMP006", "Vikram Rao", "Lab Technician", "vikram.rao@example.com", date(2023, 4, 3), "Permanent", 1),
    ("EMP007", "Neha Joshi", "Junior Research Fellow", "neha.joshi@example.com", date(2026, 11, 16), "2 years (till 15 Nov 2028)", 0),
    ("EMP008", "Rahul Bose", "Office Assistant", "rahul.bose@example.com", date(2024, 1, 15), "Contract, yearly", 1),
]


def _user(login, email, superuser=False):
    user, created = User.objects.get_or_create(username=login)
    user.email = email
    user.is_superuser = superuser
    user.is_staff = superuser
    user.is_active = True
    if created or not user.has_usable_password():
        user.set_password(DEMO_PASSWORD)  # an existing account keeps its own password
    user.save()
    return user


def next_working_day(day, cfg, skip=0):
    found = 0
    while True:
        day += timedelta(days=1)
        if is_working_day(day, cfg):
            if found == skip:
                return day
            found += 1


class Command(BaseCommand):
    help = "Create dummy staff and sample leave requests for a demo."

    def add_arguments(self, parser):
        parser.add_argument("--admin-id", default="admin", help="Login ID for you, the super-admin.")
        parser.add_argument("--admin-email", default="superadmin@example.com", help="Your email address.")
        parser.add_argument("--admin-name", default="Super Admin", help="Your name as shown on the dashboard.")
        parser.add_argument("--accrual-start", default="2026-10-01", help="Credit leave from this date (YYYY-MM-DD).")
        parser.add_argument("--no-samples", action="store_true", help="Only create people, no sample requests.")

    def handle(self, *args, **opts):
        cfg = Settings.load()
        cfg.accrual_start = date.fromisoformat(opts["accrual_start"])
        cfg.organisation_name = cfg.organisation_name or "Research Group"
        cfg.save()

        approvers = []
        for login, name, designation, email in APPROVERS:
            user = _user(login, email)
            person, _ = Person.objects.update_or_create(
                user=user,
                defaults={"full_name": name, "designation": designation, "joining_date": date(2020, 1, 1),
                          "contract_duration": "Faculty", "tracks_leave": False, "is_approver": True, "approver": None},
            )
            approvers.append(person)

        admin_user = _user(opts["admin_id"], opts["admin_email"], superuser=True)
        Person.objects.update_or_create(
            user=admin_user,
            defaults={"full_name": opts["admin_name"], "designation": "Lab Manager (super-admin)",
                      "joining_date": date(2025, 1, 1), "contract_duration": "—", "tracks_leave": True,
                      "is_approver": False, "approver": approvers[0]},
        )

        people = {}
        for login, name, designation, email, joined, contract, appr in EMPLOYEES:
            user = _user(login, email)
            people[login], _ = Person.objects.update_or_create(
                user=user,
                defaults={"full_name": name, "designation": designation, "joining_date": joined,
                          "contract_duration": contract, "tracks_leave": True, "is_approver": False,
                          "approver": approvers[appr]},
            )

        if not opts["no_samples"]:
            self._samples(people, cfg)

        self.stdout.write(self.style.SUCCESS("Demo data ready."))
        self.stdout.write(f"  Leave credited from {cfg.accrual_start:%d %b %Y}")
        self.stdout.write(f"  Password for every demo account: {DEMO_PASSWORD} (an account that already existed keeps its password)")
        self.stdout.write(f"  You (super-admin): {opts['admin_id']}")
        self.stdout.write("  Approvers: PI001 (Asha Verma), PI002 (Rohan Mehta)")
        self.stdout.write("  Employees: EMP001 … EMP008")

    def _samples(self, people, cfg):
        LeaveRequest.objects.filter(person__in=people.values()).delete()
        today = timezone.localdate()
        regular = LeaveType.objects.get(code="regular")
        on_duty = LeaveType.objects.get(code="on-duty")
        special = LeaveType.objects.get(code="special")
        S = LeaveRequest.Session

        saved_channels = notify.CHANNELS[:]
        notify.CHANNELS.clear()  # no emails while seeding
        try:
            def apply(login, ltype, start, end, session=S.FULL, why="", emergency=False):
                req, result = services.apply(people[login], ltype, start, end, session, why, emergency)
                if not req:
                    self.stdout.write(self.style.WARNING(f"  sample for {login} skipped: {result.problems}"))
                return req

            d1 = next_working_day(today, cfg, 3)
            r = apply("EMP001", regular, d1, next_working_day(d1, cfg), why="Family function in Kochi.")
            if r:
                services.decide(r, True, via="email link", note="Enjoy!")

            d2 = next_working_day(today, cfg, 8)
            apply("EMP002", regular, d2, next_working_day(d2, cfg, 1), why="Going home to Amritsar for my sister's wedding.")

            d3 = next_working_day(today, cfg, 12)
            apply("EMP003", on_duty, d3, next_working_day(d3, cfg, 3),
                  why="Presenting our paper at the national symposium in Bengaluru.")

            d4 = next_working_day(today, cfg, 5)
            r = apply("EMP004", regular, d4, d4, why="Personal work.")
            if r:
                services.decide(r, False, via="dashboard",
                                note="Our project review is that day. Could you pick another date?")

            d5 = next_working_day(today, cfg, 1)
            r = apply("EMP005", regular, d5, d5, S.AFTERNOON, why="Bank and passport office appointment.")
            if r:
                services.decide(r, True, via="email link")

            yesterday = today - timedelta(days=1)
            while not is_working_day(yesterday, cfg):
                yesterday -= timedelta(days=1)
            apply("EMP006", special, yesterday, today if is_working_day(today, cfg) else yesterday,
                  why="High fever; doctor advised two days of rest.", emergency=True)
        finally:
            notify.CHANNELS[:] = saved_channels
