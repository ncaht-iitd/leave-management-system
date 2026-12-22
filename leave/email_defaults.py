"""
Starting wording for every email. The super-admin can change the wording later
in Manage > Email wording; these defaults are only used to fill that table.
"""

DEFAULTS = {
    "new_request": {
        "purpose": "To the approver: a new leave request",
        "placeholders": "employee_name, employee_id, leave_type, dates, days, justification, flags, "
        "balance_remaining, balance_after, approve_link, reject_link, approvals_link, organisation",
        "subject": "{% if flags %}[{{ flags }}] {% endif %}Leave request: {{ employee_name }}, {{ days }} day(s), {{ dates }}",
        "body": """Dear {{ approver_name }},

{{ employee_name }} ({{ employee_id }}) has applied for leave.
{% if flags %}
Note: {{ flags }}
{% endif %}
Type:          {{ leave_type }}
Dates:         {{ dates }}
Working days:  {{ days }}
{% if deducts %}Balance:       {{ balance_remaining }} days now, {{ balance_after }} if approved
{% else %}This type of leave is not deducted from the balance.
{% endif %}
Justification:
{{ justification }}

Approve: {{ approve_link }}
Reject:  {{ reject_link }}

Each link opens a page where you confirm the decision. No login is needed.
You can also see all pending requests here: {{ approvals_link }}

{{ organisation }} Leave Management System""",
    },
    "reminder": {
        "purpose": "To the approver: reminder for a request still pending",
        "placeholders": "same as the new request email",
        "subject": "Reminder: leave request from {{ employee_name }} is waiting ({{ dates }})",
        "body": """Dear {{ approver_name }},

This leave request is still waiting for your decision.

Employee:      {{ employee_name }} ({{ employee_id }})
Type:          {{ leave_type }}
Dates:         {{ dates }}
Working days:  {{ days }}

Justification:
{{ justification }}

Approve: {{ approve_link }}
Reject:  {{ reject_link }}

{{ organisation }} Leave Management System""",
    },
    "decision": {
        "purpose": "To the employee: their request was approved or rejected",
        "placeholders": "employee_name, status, leave_type, dates, days, decision_note, balance_remaining, dashboard_link",
        "subject": "Your leave request was {{ status|lower }}: {{ dates }}",
        "body": """Dear {{ employee_name }},

Your {{ leave_type|lower }} leave for {{ dates }} ({{ days }} working day(s)) has been {{ status|lower }}.
{% if decision_note %}
Note from the approver:
{{ decision_note }}
{% endif %}{% if deducts %}
Your remaining balance is now {{ balance_remaining }} days.
{% endif %}
See your dashboard: {{ dashboard_link }}

{{ organisation }} Leave Management System""",
    },
    "cancelled": {
        "purpose": "To the approver: an approved leave was cancelled by the employee",
        "placeholders": "employee_name, leave_type, dates, days, approvals_link",
        "subject": "Leave cancelled: {{ employee_name }}, {{ dates }}",
        "body": """Dear {{ approver_name }},

{{ employee_name }} has cancelled their approved {{ leave_type|lower }} leave for {{ dates }} ({{ days }} working day(s)).
{% if deducts %}The days have been returned to their balance.
{% endif %}
{{ organisation }} Leave Management System""",
    },
}
