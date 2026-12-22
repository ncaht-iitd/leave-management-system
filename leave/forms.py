from django import forms

from .models import LeaveRequest, LeaveType


class DateInput(forms.DateInput):
    input_type = "date"


class ApplyForm(forms.Form):
    leave_type = forms.ModelChoiceField(
        queryset=LeaveType.objects.filter(active=True), empty_label=None, label="Type of leave"
    )
    session = forms.ChoiceField(
        choices=LeaveRequest.Session.choices, initial=LeaveRequest.Session.FULL,
        widget=forms.RadioSelect, label="Duration",
    )
    start_date = forms.DateField(widget=DateInput, label="From")
    end_date = forms.DateField(widget=DateInput, label="To", required=False,
                               help_text="Leave empty for a single day.")
    justification = forms.CharField(
        widget=forms.Textarea(attrs={"rows": 3, "placeholder": "A short reason your approver will read"}),
        max_length=2000, label="Justification",
    )
    is_emergency = forms.BooleanField(required=False, label="This is an emergency")

    def clean(self):
        data = super().clean()
        start, end, session = data.get("start_date"), data.get("end_date"), data.get("session")
        if start and (session != LeaveRequest.Session.FULL or not end):
            data["end_date"] = start
        if data.get("justification") is not None and not data["justification"].strip():
            self.add_error("justification", "Please write a short justification.")
        return data


class DecisionForm(forms.Form):
    note = forms.CharField(
        widget=forms.Textarea(attrs={"rows": 3}), required=False, max_length=1000,
        label="Note for the employee (optional)",
    )


class ReportForm(forms.Form):
    start = forms.DateField(widget=DateInput, label="From")
    end = forms.DateField(widget=DateInput, label="To")

    def clean(self):
        data = super().clean()
        if data.get("start") and data.get("end") and data["end"] < data["start"]:
            raise forms.ValidationError("The end date is before the start date.")
        return data


class HolidayImportForm(forms.Form):
    file = forms.FileField(
        label="Spreadsheet (.xlsx or .csv)",
        help_text="Two columns: date and holiday name. A header row is fine. "
        "Dates like 2027-01-26, 26/01/2027 or 26 Jan 2027 all work.",
    )
    replace_year = forms.BooleanField(
        required=False, label="Replace existing holidays for the years in this file",
    )
