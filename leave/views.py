import calendar
from datetime import date, timedelta

from django.contrib import admin, messages
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.db.models import Q
from django.http import HttpResponse, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import balance as bal
from . import jobs, notify, services
from .forms import ApplyForm, DecisionForm, HolidayImportForm, ReportForm
from .holidays_import import parse_holidays
from .models import EmailLog, Holiday, LeaveRequest, Person, Settings
from .reports import build_report


def _person_or_none(user):
    return getattr(user, "person", None)


# --- Calendar ----------------------------------------------------------------

def month_calendar(year: int, month: int, viewer: Person = None):
    """Weeks of day cells with holidays and leave for a month grid."""
    cfg = Settings.load()
    cal = calendar.Calendar(firstweekday=0)
    days = list(cal.itermonthdates(year, month))
    first, last = days[0], days[-1]
    holidays = {h.date: h.name for h in Holiday.objects.filter(date__gte=first, date__lte=last)}
    visible = Q(status=LeaveRequest.Status.APPROVED)
    if viewer:
        visible |= Q(person=viewer, status=LeaveRequest.Status.PENDING)
    leaves = list(
        LeaveRequest.objects.filter(visible, start_date__lte=last, end_date__gte=first)
        .select_related("person", "leave_type")
    )
    today = timezone.localdate()
    weeks, week = [], []
    for d in days:
        entries = []
        if d.weekday() not in cfg.weekend_set and d not in holidays:
            for lv in leaves:
                if lv.start_date <= d <= lv.end_date:
                    entries.append({
                        "name": lv.person.full_name.split()[0] if lv.person != viewer else "You",
                        "full_name": lv.person.full_name,
                        "pending": lv.status == LeaveRequest.Status.PENDING,
                        "half": lv.session != LeaveRequest.Session.FULL,
                        "mine": lv.person == viewer,
                    })
        week.append({
            "date": d,
            "in_month": d.month == month,
            "today": d == today,
            "weekend": d.weekday() in cfg.weekend_set,
            "holiday": holidays.get(d),
            "entries": entries,
        })
        if len(week) == 7:
            weeks.append(week)
            week = []
    prev_month = date(year, month, 1) - timedelta(days=1)
    next_month = date(year, month, 28) + timedelta(days=7)
    return {
        "weeks": weeks,
        "title": date(year, month, 1).strftime("%B %Y"),
        "prev": {"year": prev_month.year, "month": prev_month.month},
        "next": {"year": next_month.year, "month": next_month.month},
        "upcoming_holidays": Holiday.objects.filter(date__gte=today).order_by("date")[:4],
    }


def _calendar_month(request):
    today = timezone.localdate()
    try:
        year = int(request.GET.get("y", today.year))
        month = int(request.GET.get("m", today.month))
        date(year, month, 1)
    except (TypeError, ValueError):
        year, month = today.year, today.month
    return year, month


# --- Employee pages ------------------------------------------------------------

@login_required
def dashboard(request):
    person = _person_or_none(request.user)
    if person is None:
        if request.user.is_superuser:
            return redirect("admin:index")
        return render(request, "leave/no_profile.html")
    if not person.tracks_leave:
        return redirect("approvals")

    cfg = Settings.load()
    if request.method == "POST":
        form = ApplyForm(request.POST)
        if form.is_valid():
            d = form.cleaned_data
            req, result = services.apply(
                person, d["leave_type"], d["start_date"], d["end_date"], d["session"],
                d["justification"], d["is_emergency"],
            )
            if req:
                messages.success(
                    request,
                    f"Request sent to {person.approver.full_name} for approval "
                    f"({req.days.normalize():f} working day(s), {req.period_label}).",
                )
                return redirect("dashboard")
            for problem in result.problems:
                form.add_error(None, problem)
    else:
        form = ApplyForm()

    year, month = _calendar_month(request)
    context = {
        "person": person,
        "cfg": cfg,
        "balance": bal.balance_for(person, cfg=cfg),
        "form": form,
        "requests": person.requests.select_related("leave_type")[:30],
        "cal": month_calendar(year, month, viewer=person),
    }
    return render(request, "leave/dashboard.html", context)


@login_required
@require_POST
def withdraw(request, pk):
    person = _person_or_none(request.user)
    req = get_object_or_404(LeaveRequest, pk=pk)
    try:
        services.withdraw(req, person)
        messages.success(request, "Your request was withdrawn.")
    except services.ActionError as exc:
        messages.error(request, str(exc))
    return redirect("dashboard")


@login_required
@require_POST
def cancel(request, pk):
    person = _person_or_none(request.user)
    req = get_object_or_404(LeaveRequest, pk=pk)
    try:
        services.cancel(req, person)
        messages.success(request, "Your leave was cancelled and the days returned to your balance.")
    except services.ActionError as exc:
        messages.error(request, str(exc))
    return redirect("dashboard")


# --- Approver pages ------------------------------------------------------------

@login_required
def approvals(request):
    person = _person_or_none(request.user)
    if not (request.user.is_superuser or (person and person.is_approver)):
        return HttpResponseForbidden("Only approvers can see this page.")

    if request.user.is_superuser:
        pending = LeaveRequest.objects.filter(status=LeaveRequest.Status.PENDING)
        scope = "everyone"
    else:
        pending = LeaveRequest.objects.filter(status=LeaveRequest.Status.PENDING, approver=person)
        scope = "your team"
    if person:
        pending = pending.exclude(person=person)
    pending = pending.select_related("person__user", "leave_type", "approver").order_by("start_date")

    rows = []
    for req in pending:
        b = bal.balance_for(req.person)
        rows.append({"req": req, "balance": b, "after": b.remaining - req.days})

    team = Person.objects.filter(approver=person).order_by("full_name") if person else Person.objects.none()
    if request.user.is_superuser:
        team = Person.objects.filter(tracks_leave=True).order_by("full_name")
    team_rows = [{"p": p, "balance": bal.balance_for(p)} for p in team.select_related("user")]

    recent = LeaveRequest.objects.exclude(status=LeaveRequest.Status.PENDING)
    if not request.user.is_superuser:
        recent = recent.filter(approver=person)
    recent = recent.select_related("person", "leave_type").order_by("-decided_at", "-created_at")[:15]

    year, month = _calendar_month(request)
    return render(request, "leave/approvals.html", {
        "person": person, "rows": rows, "scope": scope, "team_rows": team_rows,
        "recent": recent, "cal": month_calendar(year, month, viewer=person),
    })


@login_required
@require_POST
def decide(request, pk):
    req = get_object_or_404(LeaveRequest, pk=pk)
    approve = request.POST.get("action") == "approve"
    via = "dashboard"
    if request.user.is_superuser and not (
        getattr(request.user, "person", None) and req.approver_id == request.user.person.pk
    ):
        via = "super-admin"
    try:
        services.decide(req, approve, user=request.user, via=via, note=request.POST.get("note", ""))
        messages.success(request, f"{'Approved' if approve else 'Rejected'}: {req.person.full_name}, {req.period_label}.")
    except services.ActionError as exc:
        messages.error(request, str(exc))
    return redirect("approvals")


def decide_by_email(request, token, action):
    """
    The link in the approver's email. Opening it only shows a confirmation page;
    the decision is made by the button on that page. (Email security scanners
    open links automatically, so a plain link must never change anything.)
    """
    if action not in ("approve", "reject"):
        return render(request, "leave/decide_email.html", {"error": "This link is not valid."}, status=404)
    try:
        req_id, approver_id = notify.read_decision_token(token)
    except signing.SignatureExpired:
        return render(request, "leave/decide_email.html",
                      {"error": "This link has expired. Please log in to decide."}, status=410)
    except signing.BadSignature:
        return render(request, "leave/decide_email.html", {"error": "This link is not valid."}, status=404)

    req = LeaveRequest.objects.filter(pk=req_id).select_related("person", "leave_type", "approver").first()
    if req is None:
        return render(request, "leave/decide_email.html", {"error": "This request no longer exists."}, status=404)
    if req.approver_id != approver_id:
        return render(request, "leave/decide_email.html",
                      {"error": "This request now has a different approver. Please log in to decide."}, status=409)

    form = DecisionForm(request.POST or None)
    done = None
    if request.method == "POST" and req.status == LeaveRequest.Status.PENDING and form.is_valid():
        try:
            req = services.decide(req, action == "approve", user=None, via="email link", note=form.cleaned_data["note"])
            done = req.get_status_display().lower()
        except services.ActionError as exc:
            messages.error(request, str(exc))
    return render(request, "leave/decide_email.html", {
        "req": req, "action": action, "form": form, "done": done,
        "balance": bal.balance_for(req.person),
        "already": req.status != LeaveRequest.Status.PENDING and not done,
    })


# --- Super-admin pages ------------------------------------------------------------

@staff_member_required
def report(request):
    today = timezone.localdate()
    initial = {"start": today.replace(day=1), "end": today}
    form = ReportForm(request.GET or None, initial=initial)
    if request.GET and form.is_valid():
        start, end = form.cleaned_data["start"], form.cleaned_data["end"]
        data = build_report(start, end)
        response = HttpResponse(
            data, content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        response["Content-Disposition"] = f'attachment; filename="leave-report-{start}-to-{end}.xlsx"'
        return response
    return render(request, "leave/report.html", {**admin.site.each_context(request), "form": form, "title": "Download a leave report"})


@staff_member_required
def import_holidays(request):
    form = HolidayImportForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        try:
            holidays, problems = parse_holidays(form.cleaned_data["file"])
        except Exception as exc:
            form.add_error("file", f"Could not read this file: {exc}")
        else:
            if not holidays:
                form.add_error("file", "No dates were found in this file.")
            else:
                if form.cleaned_data["replace_year"]:
                    years = {d.year for d, _ in holidays}
                    Holiday.objects.filter(date__year__in=years).delete()
                added = updated = 0
                for d, name in holidays:
                    _, created = Holiday.objects.update_or_create(date=d, defaults={"name": name})
                    added += created
                    updated += not created
                messages.success(request, f"Holidays loaded: {added} added, {updated} updated.")
                for p in problems:
                    messages.warning(request, p)
                return redirect("admin:leave_holiday_changelist")
    return render(request, "leave/import_holidays.html", {**admin.site.each_context(request), "form": form, "title": "Load holidays from a spreadsheet"})


@staff_member_required
def system_status(request):
    cfg = Settings.load()
    if request.method == "POST" and request.POST.get("action") == "test_email":
        ok = notify.send_email(
            request.user.email, "test", "Test email from the leave system",
            "If you can read this, the leave system can send email.\n",
        )
        messages.success(request, "Test email sent.") if ok else messages.error(
            request, "The test email failed. See the error below."
        )
        return redirect("system_status")
    if request.method == "POST" and request.POST.get("action") == "backup_now":
        ok = jobs.send_backup(cfg)
        messages.success(request, "Backup emailed.") if ok else messages.error(request, "The backup email failed.")
        return redirect("system_status")
    return render(request, "leave/status.html", {
        **admin.site.each_context(request),
        "title": "System status",
        "cfg": cfg,
        "email": jobs.email_health(),
        "failures": EmailLog.objects.filter(ok=False)[:10],
        "counts": {
            "people": Person.objects.count(),
            "pending": LeaveRequest.objects.filter(status=LeaveRequest.Status.PENDING).count(),
            "requests": LeaveRequest.objects.count(),
        },
        "backup_overdue": cfg.last_backup_at is None
        or timezone.now() - cfg.last_backup_at > jobs.BACKUP_EVERY + timedelta(days=1),
    })


# --- Health check for the uptime monitor ---------------------------------------------

def health(request):
    status = jobs.health_check()
    body = "LMS-OK" if status["ok"] else f"LMS-PROBLEM email={status['email']} {status['detail']}"
    if request.GET.get("format") == "json":
        return JsonResponse(status, status=200 if status["ok"] else 503)
    return HttpResponse(body, content_type="text/plain", status=200 if status["ok"] else 503)
