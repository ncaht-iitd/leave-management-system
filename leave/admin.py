"""
The Manage panel (/manage/) — where the super-admin runs the system day to day.

Everything a non-technical operator needs is here: people and roles, approvers,
holidays, leave types, rule numbers and texts, email wording, balance
corrections, reports and the system status page.
"""
import secrets

from django import forms
from django.contrib import admin, messages
from django.contrib.admin.models import LogEntry
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import PasswordResetForm
from django.contrib.auth.models import Group
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.html import format_html

from . import balance as bal
from . import services
from .models import Adjustment, EmailLog, EmailTemplate, Holiday, LeaveRequest, LeaveType, Person, Settings

User = get_user_model()

admin.site.unregister(Group)
admin.site.unregister(User)


# --- People ----------------------------------------------------------------------

class PersonForm(forms.ModelForm):
    employee_id = forms.CharField(
        max_length=150, label="Login ID",
        help_text="What the person types to log in, e.g. EMP012. Letters, digits and @ . + - _ only.",
    )
    email = forms.EmailField(help_text="Leave emails and password-reset links go here.")
    new_password = forms.CharField(
        required=False, label="Set a password",
        widget=forms.PasswordInput(render_value=False),
        help_text="Optional. Leave empty and use the action “Email a link to set their password” instead.",
    )
    is_superadmin = forms.BooleanField(
        required=False, label="Super-admin", help_text="Can open this Manage panel and change everything here."
    )
    is_active = forms.BooleanField(
        required=False, initial=True, label="Can log in", help_text="Untick when someone leaves instead of deleting them."
    )

    class Meta:
        model = Person
        fields = [
            "full_name", "designation", "joining_date", "contract_duration",
            "tracks_leave", "is_approver", "approver", "opening_balance",
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        user = self.instance.user if self.instance.pk else None
        if user:
            self.fields["employee_id"].initial = user.username
            self.fields["email"].initial = user.email
            self.fields["is_superadmin"].initial = user.is_superuser
            self.fields["is_active"].initial = user.is_active
        if "approver" in self.fields and self.instance.pk:
            self.fields["approver"].queryset = Person.objects.filter(is_approver=True).exclude(pk=self.instance.pk)

    def clean_employee_id(self):
        value = self.cleaned_data["employee_id"].strip()
        existing = User.objects.filter(username__iexact=value)
        if self.instance.pk:
            existing = existing.exclude(pk=self.instance.user_id)
        if existing.exists():
            raise forms.ValidationError("Someone already has this login ID.")
        return value

    def clean_email(self):
        value = self.cleaned_data["email"].strip().lower()
        existing = User.objects.filter(email__iexact=value)
        if self.instance.pk:
            existing = existing.exclude(pk=self.instance.user_id)
        if existing.exists():
            raise forms.ValidationError("Someone already uses this email address.")
        return value

    def clean_new_password(self):
        value = self.cleaned_data.get("new_password")
        if value and len(value) < 8:
            raise forms.ValidationError("Use at least 8 characters.")
        return value


@admin.register(Person)
class PersonAdmin(admin.ModelAdmin):
    form = PersonForm
    list_display = ["full_name", "login_id", "role_badges", "approver", "joining_date", "balance_now", "can_log_in"]
    list_filter = ["is_approver", "tracks_leave", "user__is_superuser", "user__is_active"]
    search_fields = ["full_name", "user__username", "user__email", "designation"]
    autocomplete_fields = []
    actions = ["send_password_link"]
    fieldsets = [
        ("Login", {"fields": ["employee_id", "email", "new_password", "is_active"]}),
        ("Details shown on the dashboard", {"fields": ["full_name", "designation", "joining_date", "contract_duration"]}),
        ("Role and approval", {"fields": ["tracks_leave", "approver", "is_approver", "is_superadmin"]}),
        ("Starting balance", {"fields": ["opening_balance"], "classes": ["collapse"]}),
    ]

    def formfield_for_dbfield(self, db_field, request, **kwargs):
        field = super().formfield_for_dbfield(db_field, request, **kwargs)
        if db_field.name == "approver" and field is not None:
            # No add/edit/delete shortcuts next to the approver: deleting from there would delete the professor.
            w = field.widget
            w.can_add_related = w.can_change_related = w.can_delete_related = w.can_view_related = False
        return field

    @admin.display(description="Login ID", ordering="user__username")
    def login_id(self, obj):
        return obj.user.username

    @admin.display(description="Roles")
    def role_badges(self, obj):
        roles = []
        if obj.user.is_superuser:
            roles.append("Super-admin")
        if obj.is_approver:
            roles.append("Approver")
        if obj.tracks_leave:
            roles.append("Employee")
        return ", ".join(roles) or "—"

    @admin.display(description="Leave left")
    def balance_now(self, obj):
        if not obj.tracks_leave:
            return "—"
        b = bal.balance_for(obj)
        return f"{b.remaining.normalize():f} of {b.total.normalize():f}"

    @admin.display(description="Can log in", boolean=True)
    def can_log_in(self, obj):
        return obj.user.is_active

    def save_model(self, request, obj, form, change):
        data = form.cleaned_data
        user = obj.user if change else User()
        user.username = data["employee_id"]
        user.email = data["email"]
        user.first_name = obj.full_name.split()[0] if obj.full_name else ""
        user.is_superuser = data["is_superadmin"]
        user.is_staff = data["is_superadmin"]
        user.is_active = data["is_active"]
        if data.get("new_password"):
            user.set_password(data["new_password"])
        elif not change:
            user.set_unusable_password()
        user.save()
        obj.user = user
        super().save_model(request, obj, form, change)
        if not change and not data.get("new_password"):
            messages.info(
                request,
                f"{obj.full_name} has no password yet. Select them in the list and use "
                "“Email a link to set their password”.",
            )

    def delete_model(self, request, obj):
        obj.user.delete()  # removes the person too

    def delete_queryset(self, request, queryset):
        User.objects.filter(person__in=queryset).delete()

    @admin.action(description="Email a link to set their password")
    def send_password_link(self, request, queryset):
        sent = 0
        for person in queryset.select_related("user"):
            form = PasswordResetForm({"email": person.user.email})
            if form.is_valid():
                # Users without a usable password are skipped by Django, so make one first.
                if not person.user.has_usable_password():
                    person.user.set_password(secrets.token_urlsafe(24))
                    person.user.save(update_fields=["password"])
                form.save(
                    request=request, use_https=request.is_secure(),
                    subject_template_name="registration/password_set_subject.txt",
                    email_template_name="registration/password_set_email.txt",
                    html_email_template_name="registration/password_set_email.html",
                )
                sent += 1
        self.message_user(request, f"Password links sent to {sent} people.")


# --- Holidays and leave types -------------------------------------------------------

@admin.register(Holiday)
class HolidayAdmin(admin.ModelAdmin):
    list_display = ["date", "weekday", "name"]
    list_filter = [("date", admin.DateFieldListFilter)]
    date_hierarchy = "date"
    search_fields = ["name"]
    change_list_template = "admin/leave/holiday/change_list.html"

    @admin.display(description="Day")
    def weekday(self, obj):
        return obj.date.strftime("%A")


@admin.register(LeaveType)
class LeaveTypeAdmin(admin.ModelAdmin):
    list_display = ["name", "deducts_balance", "active", "description", "order"]
    list_editable = ["order", "active"]
    prepopulated_fields = {"code": ["name"]}


# --- Requests and corrections ----------------------------------------------------------

@admin.register(LeaveRequest)
class LeaveRequestAdmin(admin.ModelAdmin):
    list_display = ["person", "leave_type", "period", "days", "status_badge", "flags", "approver", "created_at"]
    list_filter = ["status", "leave_type", "is_emergency", "is_late", "approver"]
    search_fields = ["person__full_name", "person__user__username", "justification"]
    date_hierarchy = "start_date"
    actions = ["approve_selected", "reject_selected"]
    readonly_fields = [
        "person", "leave_type", "start_date", "end_date", "session", "days", "justification",
        "is_emergency", "is_late", "status", "approver", "created_at", "decided_at", "decided_by",
        "decided_via", "decision_note", "reminder_sent_at", "closed_at",
    ]

    def has_add_permission(self, request):
        return False  # people apply from their dashboard so the rules always run

    def has_change_permission(self, request, obj=None):
        return False  # decisions go through the actions below, so emails and records stay consistent

    @admin.display(description="Dates", ordering="start_date")
    def period(self, obj):
        return obj.period_label

    @admin.display(description="Status", ordering="status")
    def status_badge(self, obj):
        return format_html('<span class="lms-status lms-{}">{}</span>', obj.status, obj.get_status_display())

    @admin.display(description="Flags")
    def flags(self, obj):
        return " · ".join(f for f, on in (("Emergency", obj.is_emergency), ("Late", obj.is_late)) if on) or ""

    def _decide(self, request, queryset, approve):
        done = 0
        for req in queryset:
            try:
                services.decide(req, approve, user=request.user, via="super-admin")
                done += 1
            except services.ActionError as exc:
                self.message_user(request, f"{req}: {exc}", level=messages.WARNING)
        self.message_user(request, f"{done} request(s) {'approved' if approve else 'rejected'}.")

    @admin.action(description="Approve selected pending requests (on the approver's behalf)")
    def approve_selected(self, request, queryset):
        self._decide(request, queryset, True)

    @admin.action(description="Reject selected pending requests (on the approver's behalf)")
    def reject_selected(self, request, queryset):
        self._decide(request, queryset, False)


@admin.register(Adjustment)
class AdjustmentAdmin(admin.ModelAdmin):
    list_display = ["person", "days", "reason", "effective_date", "created_by", "created_at"]
    list_filter = ["person"]
    search_fields = ["person__full_name", "reason"]
    readonly_fields = ["created_by", "created_at"]

    def save_model(self, request, obj, form, change):
        if not obj.created_by_id:
            obj.created_by = request.user
        super().save_model(request, obj, form, change)


# --- Settings and wording -------------------------------------------------------------

@admin.register(Settings)
class SettingsAdmin(admin.ModelAdmin):
    fieldsets = [
        (None, {"fields": ["organisation_name"]}),
        ("Leave rules", {"fields": ["accrual_start", "monthly_credit", "backdate_limit_days", "reminder_after_days", "weekend_days"]}),
        ("Rules shown on the dashboard", {"fields": ["rules_text"]}),
    ]

    def has_add_permission(self, request):
        return not Settings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False

    def changelist_view(self, request, extra_context=None):
        obj = Settings.load()
        return redirect(reverse("admin:leave_settings_change", args=[obj.pk]))


@admin.register(EmailTemplate)
class EmailTemplateAdmin(admin.ModelAdmin):
    list_display = ["purpose", "subject"]
    readonly_fields = ["purpose", "placeholders"]
    fields = ["purpose", "placeholders", "subject", "body"]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(EmailLog)
class EmailLogAdmin(admin.ModelAdmin):
    list_display = ["created_at", "ok", "kind", "to", "subject"]
    list_filter = ["ok", "kind"]
    search_fields = ["to", "subject", "error"]
    readonly_fields = ["created_at", "ok", "kind", "to", "subject", "error"]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(LogEntry)
class ChangeHistoryAdmin(admin.ModelAdmin):
    """Every change made in this panel: who, what and when."""

    list_display = ["action_time", "user", "content_type", "object_repr", "action_label", "change_message"]
    list_filter = ["user", "content_type"]
    search_fields = ["object_repr", "change_message"]
    date_hierarchy = "action_time"

    @admin.display(description="Action")
    def action_label(self, obj):
        return {1: "Added", 2: "Changed", 3: "Deleted"}.get(obj.action_flag, "")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser


LogEntry._meta.verbose_name = "Change history"
LogEntry._meta.verbose_name_plural = "Change history"
