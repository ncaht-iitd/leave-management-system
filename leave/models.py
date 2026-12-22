"""
Data model.

Person        one per login: employee details, role switches, assigned approver
Holiday       organisation-wide holiday list
LeaveType     Regular / On-duty / Special (editable in the Manage panel)
LeaveRequest  one application, with its status history fields
Adjustment    a manual change to someone's balance, always with a reason
Settings      the single row of rule numbers and texts the super-admin edits
EmailTemplate editable wording of every email
EmailLog      every email the system tried to send, and whether it worked
"""
from decimal import Decimal

from django.conf import settings as django_settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

HALF = Decimal("0.5")


class Settings(models.Model):
    """One row only. Edited by the super-admin in Manage > Settings."""

    organisation_name = models.CharField(max_length=120, default="Research Group")
    accrual_start = models.DateField(
        help_text="The month leave starts being credited from (the 1st of this month). "
        "Nobody earns leave for months before this date."
    )
    monthly_credit = models.DecimalField(
        max_digits=4, decimal_places=1, default=Decimal("2.5"),
        help_text="Days of regular leave each person earns on the 1st of every month.",
    )
    backdate_limit_days = models.PositiveSmallIntegerField(
        default=7, help_text="How many days in the past a leave may start (for applications made after the fact)."
    )
    reminder_after_days = models.PositiveSmallIntegerField(
        default=2, help_text="Send the approver one reminder if a request is still pending after this many days."
    )
    rules_text = models.TextField(
        help_text="Shown to everyone on the dashboard. Plain text; each line becomes a bullet."
    )
    weekend_days = models.CharField(
        max_length=20, default="5,6",
        help_text="Days off every week, as numbers: Monday=0 … Sunday=6. Default 5,6 = Saturday and Sunday.",
    )
    # Housekeeping written by the system, shown on the System status page.
    last_jobs_run_at = models.DateTimeField(null=True, blank=True, editable=False)
    last_backup_at = models.DateTimeField(null=True, blank=True, editable=False)

    class Meta:
        verbose_name = "Settings"
        verbose_name_plural = "Settings"

    def __str__(self):
        return "Leave settings"

    @property
    def weekend_set(self):
        return {int(x) for x in self.weekend_days.split(",") if x.strip().isdigit()}

    def rules_lines(self):
        return [line.strip("-• ").strip() for line in self.rules_text.splitlines() if line.strip()]

    @classmethod
    def load(cls):
        obj = cls.objects.first()
        if obj is None:
            obj = cls.objects.create(
                accrual_start=timezone.localdate().replace(day=1),
                rules_text=DEFAULT_RULES,
            )
        return obj

    def save(self, *args, **kwargs):
        if not self.pk and Settings.objects.exists():
            raise ValidationError("There can only be one Settings row.")
        super().save(*args, **kwargs)


DEFAULT_RULES = """Every employee earns 2.5 days of leave each month (2 full days and 1 half day), credited on the 1st.
Unused leave carries forward to the next month, so you can save up for a longer break.
Please apply at least 1 day before your leave starts, unless it is an emergency.
Only working days are counted. Weekends and institute holidays inside your leave are not deducted.
Every request needs a short justification and is approved by your assigned professor.
On-duty leave (conferences, field work, workshops) and special leave (medical, maternity, paternity) need approval but are not deducted from your balance."""


class Person(models.Model):
    user = models.OneToOneField(django_settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="person")
    full_name = models.CharField(max_length=120)
    designation = models.CharField(max_length=120, blank=True)
    joining_date = models.DateField()
    contract_duration = models.CharField(
        max_length=80, blank=True, help_text="Shown on the profile only, e.g. “3 years (till 31 Mar 2029)”."
    )
    tracks_leave = models.BooleanField(
        "Takes leave here", default=True, help_text="Untick for people who only approve and never apply for leave here."
    )
    is_approver = models.BooleanField("Approver", default=False, help_text="Can approve leave for the people assigned to them.")
    approver = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.SET_NULL, related_name="team",
        limit_choices_to={"is_approver": True},
        help_text="Who approves this person's leave.",
    )
    opening_balance = models.DecimalField(
        max_digits=5, decimal_places=1, default=Decimal("0"),
        help_text="Leave the person already had on the accrual start date (0 for a fresh start).",
    )

    class Meta:
        ordering = ["full_name"]
        verbose_name = "Person"
        verbose_name_plural = "People"

    def __str__(self):
        return self.full_name

    @property
    def email(self):
        return self.user.email

    @property
    def employee_id(self):
        return self.user.username

    def clean(self):
        if self.approver_id and self.approver_id == self.pk:
            raise ValidationError({"approver": "Nobody can approve their own leave. Pick someone else."})
        if self.tracks_leave and not self.approver_id:
            raise ValidationError({"approver": "Everyone who takes leave needs an assigned approver."})


class Holiday(models.Model):
    date = models.DateField(unique=True)
    name = models.CharField(max_length=120)

    class Meta:
        ordering = ["date"]

    def __str__(self):
        return f"{self.date:%d %b %Y} – {self.name}"


class LeaveType(models.Model):
    name = models.CharField(max_length=60, unique=True)
    code = models.SlugField(max_length=30, unique=True, help_text="Short internal name, e.g. regular, on-duty, special.")
    deducts_balance = models.BooleanField(
        default=True, help_text="Ticked: days are taken from the balance and the balance is checked before applying."
    )
    description = models.CharField(max_length=200, blank=True)
    active = models.BooleanField(default=True)
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order", "name"]

    def __str__(self):
        return self.name


class LeaveRequest(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        WITHDRAWN = "withdrawn", "Withdrawn"
        CANCELLED = "cancelled", "Cancelled"

    class Session(models.TextChoices):
        FULL = "full", "Full day(s)"
        MORNING = "morning", "Half day – morning"
        AFTERNOON = "afternoon", "Half day – afternoon"

    person = models.ForeignKey(Person, on_delete=models.CASCADE, related_name="requests")
    leave_type = models.ForeignKey(LeaveType, on_delete=models.PROTECT)
    start_date = models.DateField()
    end_date = models.DateField()
    session = models.CharField(max_length=10, choices=Session.choices, default=Session.FULL)
    days = models.DecimalField(max_digits=5, decimal_places=1, help_text="Working days, worked out by the system.")
    justification = models.TextField()
    is_emergency = models.BooleanField(default=False)
    is_late = models.BooleanField(default=False, help_text="Applied after the leave had already started.")

    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    approver = models.ForeignKey(
        Person, on_delete=models.SET_NULL, null=True, related_name="requests_to_approve",
        help_text="The approver at the time of applying.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    decided_by = models.ForeignKey(
        django_settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    decided_via = models.CharField(max_length=20, blank=True, help_text="email link, dashboard or Manage panel")
    decision_note = models.TextField(blank=True)
    reminder_sent_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True, help_text="When it was withdrawn or cancelled.")

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.person} · {self.leave_type} · {self.period_label}"

    @property
    def period_label(self):
        s, e = self.start_date, self.end_date
        if self.session != self.Session.FULL:
            return f"{s:%a} {s.day} {s:%b %Y} ({self.get_session_display().split('– ')[-1]})"
        if s == e:
            return f"{s:%a} {s.day} {s:%b %Y}"
        if s.year != e.year:
            return f"{s.day} {s:%b %Y} – {e.day} {e:%b %Y}"
        return f"{s.day} {s:%b} – {e.day} {e:%b %Y}"

    @property
    def can_withdraw(self):
        return self.status == self.Status.PENDING

    @property
    def can_cancel(self):
        return self.status == self.Status.APPROVED and self.start_date > timezone.localdate()


class Adjustment(models.Model):
    """A manual correction to someone's regular leave balance."""

    person = models.ForeignKey(Person, on_delete=models.CASCADE, related_name="adjustments")
    days = models.DecimalField(
        max_digits=5, decimal_places=1, help_text="Positive adds leave, negative removes it, in steps of 0.5."
    )
    reason = models.CharField(max_length=250)
    effective_date = models.DateField(default=timezone.localdate)
    created_by = models.ForeignKey(django_settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-effective_date", "-created_at"]
        verbose_name = "Balance correction"
        verbose_name_plural = "Balance corrections"

    def __str__(self):
        return f"{self.person}: {self.days:+} ({self.reason})"

    def clean(self):
        if self.days is not None and (self.days * 2) % 1 != 0:
            raise ValidationError({"days": "Use steps of half a day, e.g. 1, 1.5 or -0.5."})
        if self.days == 0:
            raise ValidationError({"days": "A correction of 0 days changes nothing."})


class EmailTemplate(models.Model):
    """Editable wording for each email. Placeholders in {{ double braces }} are filled in by the system."""

    key = models.SlugField(max_length=40, unique=True, editable=False)
    purpose = models.CharField(max_length=120, editable=False)
    subject = models.CharField(max_length=200)
    body = models.TextField()
    placeholders = models.CharField(max_length=400, editable=False, blank=True)

    class Meta:
        ordering = ["key"]
        verbose_name = "Email wording"
        verbose_name_plural = "Email wording"

    def __str__(self):
        return self.purpose


class EmailLog(models.Model):
    to = models.CharField(max_length=400)
    subject = models.CharField(max_length=250)
    kind = models.CharField(max_length=40)
    ok = models.BooleanField(default=True)
    error = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Email sent"
        verbose_name_plural = "Emails sent"

    def __str__(self):
        return f"{'OK' if self.ok else 'FAILED'} · {self.kind} · {self.to}"
