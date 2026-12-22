"""
Starting data every installation needs:
- the three leave types agreed in the Phase 1 spec
- the settings row (leave credited from 1 January 2027)
- the editable email wording
- IIT Delhi's holiday list for 2027 (notification IITD-8502/1/2025-CDN-Part(1)/8712, 25.11.2026)
"""
from datetime import date
from decimal import Decimal

from django.db import migrations

IITD_2027 = [
    (date(2027, 1, 14), "Makar Sankranti / Magha Bihu"),
    (date(2027, 1, 26), "Republic Day"),
    (date(2027, 3, 10), "Id-ul-Fitr"),
    (date(2027, 3, 23), "Holi"),
    (date(2027, 3, 26), "Good Friday"),
    (date(2027, 4, 15), "Ram Navami"),
    (date(2027, 4, 19), "Mahavir Jayanti"),
    (date(2027, 5, 17), "Id-ul-Zuha (Bakrid)"),
    (date(2027, 5, 20), "Budha Purnima"),
    (date(2027, 6, 16), "Muharram"),
    (date(2027, 8, 15), "Independence Day / Milad-un-Nabi (Id-e-Milad)"),
    (date(2027, 8, 25), "Janmashtami (Vaishnav)"),
    (date(2027, 10, 2), "Mahatma Gandhi's Birthday"),
    (date(2027, 10, 9), "Dussehra (Vijaya Dashmi)"),
    (date(2027, 10, 28), "Naraka Chaturdasi"),
    (date(2027, 10, 29), "Diwali (Deepavali)"),
    (date(2027, 11, 14), "Guru Nanak's Birthday"),
    (date(2027, 12, 25), "Christmas Day"),
]

LEAVE_TYPES = [
    ("Regular", "regular", True, "Personal leave, including emergencies. Deducted from the balance.", 1),
    ("On-duty", "on-duty", False, "Conferences, field work, workshops. Not deducted.", 2),
    ("Special", "special", False, "Medical, maternity, paternity. Not deducted.", 3),
]


def forwards(apps, schema_editor):
    from leave.email_defaults import DEFAULTS
    from leave.models import DEFAULT_RULES

    Settings = apps.get_model("leave", "Settings")
    LeaveType = apps.get_model("leave", "LeaveType")
    Holiday = apps.get_model("leave", "Holiday")
    EmailTemplate = apps.get_model("leave", "EmailTemplate")

    if not Settings.objects.exists():
        Settings.objects.create(
            organisation_name="Research Group",
            accrual_start=date(2027, 1, 1),
            monthly_credit=Decimal("2.5"),
            rules_text=DEFAULT_RULES,
        )
    for name, code, deducts, description, order in LEAVE_TYPES:
        LeaveType.objects.get_or_create(
            code=code, defaults={"name": name, "deducts_balance": deducts, "description": description, "order": order}
        )
    for day, name in IITD_2027:
        Holiday.objects.get_or_create(date=day, defaults={"name": name})
    for key, tpl in DEFAULTS.items():
        EmailTemplate.objects.get_or_create(
            key=key,
            defaults={"purpose": tpl["purpose"], "subject": tpl["subject"], "body": tpl["body"], "placeholders": tpl["placeholders"]},
        )


class Migration(migrations.Migration):
    dependencies = [("leave", "0001_initial")]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
