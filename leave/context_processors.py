from .models import LeaveRequest, Settings


def site(request):
    try:
        org = Settings.load().organisation_name
    except Exception:  # database not ready (first deploy, migrations)
        return {"org_name": "Leave system", "me": None, "pending_to_approve": 0}
    person = getattr(request.user, "person", None) if request.user.is_authenticated else None
    pending = 0
    if request.user.is_authenticated:
        qs = LeaveRequest.objects.filter(status=LeaveRequest.Status.PENDING)
        if person:
            qs = qs.exclude(person=person)
        if request.user.is_superuser:
            pending = qs.count()
        elif person and person.is_approver:
            pending = qs.filter(approver=person).count()
    return {"org_name": org, "me": person, "pending_to_approve": pending}
