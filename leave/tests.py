"""
Automated checks for the leave rules and the approval flow.

Run with:  python manage.py test leave
"""
import io
from datetime import date, timedelta
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import balance as bal
from . import jobs, notify, services
from .holidays_import import parse_holidays
from .models import Adjustment, Holiday, LeaveRequest, LeaveType, Person, Settings
from .rules import check_request

User = get_user_model()
FULL = LeaveRequest.Session.FULL

# A fixed "today" so the tests don't depend on when they run: Wednesday 10 Feb 2027.
TODAY = date(2027, 2, 10)


def make_person(login, name, approver=None, joined=date(2026, 6, 1), approver_role=False, tracks=True, superuser=False):
    user = User.objects.create_user(login, f"{login.lower()}@lab.test", "pass-12345-word")
    user.is_superuser = user.is_staff = superuser
    user.save()
    return Person.objects.create(
        user=user, full_name=name, joining_date=joined, tracks_leave=tracks,
        is_approver=approver_role, approver=approver,
    )


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend", SITE_URL="http://testserver")
class Base(TestCase):
    def setUp(self):
        self.cfg = Settings.load()
        self.cfg.accrual_start = date(2027, 1, 1)
        self.cfg.save()
        self.regular = LeaveType.objects.get(code="regular")
        self.on_duty = LeaveType.objects.get(code="on-duty")
        self.prof = make_person("PI1", "Prof Asha", approver_role=True, tracks=False)
        self.emp = make_person("E1", "Priya Nair", approver=self.prof)
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)


class WorkingDays(Base):
    def test_weekends_and_holidays_are_not_counted(self):
        # Mon 25 Jan – Fri 29 Jan 2027 includes Republic Day (Tue 26 Jan, from the IIT Delhi list).
        self.assertEqual(bal.working_days(date(2027, 1, 25), date(2027, 1, 29)), 4)
        # Fri 22 Jan – Mon 25 Jan: the weekend in between is not counted.
        self.assertEqual(bal.working_days(date(2027, 1, 22), date(2027, 1, 25)), 2)

    def test_half_day(self):
        self.assertEqual(bal.working_days(date(2027, 2, 15), date(2027, 2, 15), LeaveRequest.Session.MORNING), Decimal("0.5"))
        self.assertEqual(bal.working_days(date(2027, 2, 13), date(2027, 2, 13), LeaveRequest.Session.MORNING), 0)


class Accrual(Base):
    def test_credit_from_start_month(self):
        # January and February 2027 credited by 10 Feb.
        self.assertEqual(bal.credited(self.emp, TODAY), Decimal("5.0"))

    def test_mid_month_joiner_is_pro_rated(self):
        late = make_person("E2", "Neha", approver=self.prof, joined=date(2027, 1, 16))
        # 16 of 31 days in January → 2.5 × 16/31 = 1.29 → 1.5, plus February 2.5.
        self.assertEqual(bal.credited(late, TODAY), Decimal("4.0"))

    def test_nothing_before_accrual_start(self):
        self.assertEqual(bal.credited(self.emp, date(2026, 12, 31)), 0)

    def test_balance_includes_corrections_and_approved_leave(self):
        Adjustment.objects.create(person=self.emp, days=Decimal("1.5"), reason="Carried over from old system")
        req, _ = services.apply(self.emp, self.regular, date(2027, 2, 15), date(2027, 2, 16), FULL, "Trip", False)
        b = bal.balance_for(self.emp)
        self.assertEqual((b.total, b.pending, b.available), (Decimal("6.5"), 2, Decimal("4.5")))
        services.decide(req, True, via="dashboard")
        b = bal.balance_for(self.emp)
        self.assertEqual((b.remaining, b.used, b.pending), (Decimal("4.5"), 2, 0))


class FirstCheck(Base):
    def test_not_enough_balance_is_rejected_with_a_reason(self):
        result = check_request(self.emp, self.regular, date(2027, 2, 15), date(2027, 2, 22))  # 6 working days
        self.assertFalse(result.ok)
        self.assertIn("Not enough leave balance", result.problems[0])

    def test_pending_requests_count_against_what_is_available(self):
        services.apply(self.emp, self.regular, date(2027, 2, 15), date(2027, 2, 18), FULL, "a", False)  # 4 days
        result = check_request(self.emp, self.regular, date(2027, 2, 22), date(2027, 2, 23))  # 2 more > 1 left
        self.assertFalse(result.ok)

    def test_on_duty_is_not_limited_by_balance(self):
        result = check_request(self.emp, self.on_duty, date(2027, 2, 15), date(2027, 2, 26))
        self.assertTrue(result.ok, result.problems)

    def test_overlap_is_rejected_but_two_different_halves_are_fine(self):
        services.apply(self.emp, self.regular, date(2027, 2, 15), date(2027, 2, 15), LeaveRequest.Session.MORNING, "a", False)
        self.assertTrue(check_request(self.emp, self.regular, date(2027, 2, 15), date(2027, 2, 15), LeaveRequest.Session.AFTERNOON).ok)
        self.assertFalse(check_request(self.emp, self.regular, date(2027, 2, 15), date(2027, 2, 16)).ok)

    def test_back_dating_limit(self):
        self.assertTrue(check_request(self.emp, self.regular, date(2027, 2, 3), date(2027, 2, 3)).ok)  # 7 days ago
        self.assertFalse(check_request(self.emp, self.regular, date(2027, 2, 2), date(2027, 2, 2)).ok)  # 8 days ago

    def test_late_flag(self):
        req, result = services.apply(self.emp, self.regular, date(2027, 2, 9), date(2027, 2, 9), FULL, "Ill", True)
        self.assertTrue(req.is_late and req.is_emergency)

    def test_only_weekend_or_holiday_selected(self):
        self.assertFalse(check_request(self.emp, self.regular, date(2027, 2, 13), date(2027, 2, 14)).ok)


class Approval(Base):
    def _apply(self):
        req, result = services.apply(self.emp, self.regular, date(2027, 2, 15), date(2027, 2, 15), FULL, "Doctor visit", False)
        self.assertTrue(result.ok, result.problems)
        return req

    def test_approver_is_emailed_with_working_links(self):
        with self.captureOnCommitCallbacks(execute=True):
            req = self._apply()
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["pi1@lab.test"])
        self.assertIn("Doctor visit", mail.outbox[0].body)
        link = notify.decision_links(req)["approve_link"].replace("http://testserver", "")

        # Opening the link (as an email scanner would) changes nothing.
        self.assertEqual(self.client.get(link).status_code, 200)
        req.refresh_from_db()
        self.assertEqual(req.status, LeaveRequest.Status.PENDING)

        # Confirming on the page approves it and emails the employee.
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(link, {"note": "OK"})
        req.refresh_from_db()
        self.assertEqual((req.status, req.decided_via, req.decided_by), ("approved", "email link", self.prof.user))
        self.assertEqual(mail.outbox[-1].to, ["e1@lab.test"])

        # Using the link again does nothing.
        response = self.client.post(link, {"note": ""})
        self.assertContains(response, "Already decided")

    def test_tampered_link_is_refused(self):
        req = self._apply()
        link = notify.decision_links(req)["approve_link"].replace("http://testserver", "")
        bad = link.replace("/approve/", "x/approve/")
        self.assertEqual(self.client.get(bad).status_code, 404)

    def test_nobody_approves_their_own_leave(self):
        admin = make_person("ADM", "Admin", approver=self.prof, superuser=True)
        req, _ = services.apply(admin, self.regular, date(2027, 2, 15), date(2027, 2, 15), FULL, "x", False)
        with self.assertRaises(services.ActionError):
            services.decide(req, True, user=admin.user)

    def test_other_approver_cannot_decide(self):
        other = make_person("PI2", "Prof Rohan", approver_role=True, tracks=False)
        req = self._apply()
        with self.assertRaises(services.ActionError):
            services.decide(req, True, user=other.user)

    def test_super_admin_can_decide_on_behalf(self):
        admin = make_person("ADM", "Admin", approver=self.prof, superuser=True)
        req = self._apply()
        services.decide(req, False, user=admin.user, via="super-admin")
        req.refresh_from_db()
        self.assertEqual(req.status, "rejected")

    def test_withdraw_and_cancel(self):
        req = self._apply()
        services.withdraw(req, self.emp)
        req2 = self._apply()
        services.decide(req2, True)
        req2.refresh_from_db()
        with self.captureOnCommitCallbacks(execute=True):
            services.cancel(req2, self.emp)
        self.assertEqual(bal.balance_for(self.emp).used, 0)
        self.assertIn("cancelled", mail.outbox[-1].subject.lower())

    def test_dashboard_apply_and_reject_message(self):
        self.client.force_login(self.emp.user)
        response = self.client.post(reverse("dashboard"), {
            "leave_type": self.regular.pk, "session": "full", "start_date": "2027-02-15",
            "end_date": "2027-02-26", "justification": "Long trip",
        })
        self.assertContains(response, "Not enough leave balance")
        response = self.client.post(reverse("dashboard"), {
            "leave_type": self.regular.pk, "session": "full", "start_date": "2027-02-15",
            "end_date": "2027-02-16", "justification": "Short trip",
        })
        self.assertRedirects(response, reverse("dashboard"))
        self.assertEqual(LeaveRequest.objects.count(), 1)


class Reminders(Base):
    def test_one_reminder_after_two_days(self):
        req, _ = services.apply(self.emp, self.regular, date(2027, 2, 15), date(2027, 2, 15), FULL, "x", False)
        LeaveRequest.objects.filter(pk=req.pk).update(created_at=timezone.now() - timedelta(days=3))
        self.assertEqual(jobs.send_reminders(self.cfg), 1)
        self.assertEqual(jobs.send_reminders(self.cfg), 0)
        self.assertIn("Reminder", mail.outbox[-1].subject)


class Operations(Base):
    def test_health_endpoint_and_backup(self):
        make_person("ADM", "Admin", approver=self.prof, superuser=True)
        jobs._state["last_check"] = 0
        response = self.client.get("/health/")
        self.assertContains(response, "LMS-OK")
        self.assertTrue(any("backup" in m.subject.lower() for m in mail.outbox))

    def test_email_failure_is_reported(self):
        with mock.patch("django.core.mail.EmailMessage.send", side_effect=OSError("Gmail down")):
            self.assertFalse(notify.send_email("x@lab.test", "test", "s", "b"))
        self.assertTrue(jobs.email_health()["failing"])
        jobs._state["last_check"] = 0
        with mock.patch("leave.jobs.run_due_jobs", return_value={}):
            response = self.client.get("/health/")
        self.assertEqual(response.status_code, 503)

    def test_report_builds(self):
        from .reports import build_report
        services.apply(self.emp, self.regular, date(2027, 2, 15), date(2027, 2, 15), FULL, "x", False)
        self.assertGreater(len(build_report(date(2027, 1, 1), date(2027, 2, 28))), 1000)

    def test_holiday_import_csv(self):
        csv = "S.No,Holiday,Date\n1,Founders Day,2027-03-01\n2,Lab picnic,05/04/2027\n"
        holidays, problems = parse_holidays(SimpleUploadedFile("h.csv", csv.encode()))
        self.assertEqual(holidays, [(date(2027, 3, 1), "Founders Day"), (date(2027, 4, 5), "Lab picnic")])
        self.assertEqual(problems, [])

    def test_iitd_holidays_loaded(self):
        self.assertEqual(Holiday.objects.filter(date__year=2027).count(), 18)

    def test_manage_panel_adds_a_person(self):
        admin = make_person("ADM", "Admin", approver=self.prof, superuser=True)
        self.client.force_login(admin.user)
        response = self.client.post(reverse("admin:leave_person_add"), {
            "employee_id": "EMP050", "email": "new@example.org", "new_password": "", "is_active": "on",
            "full_name": "New Person", "designation": "JRF", "joining_date": "2027-02-01",
            "contract_duration": "2 years", "tracks_leave": "on", "approver": self.prof.pk,
            "opening_balance": "0",
        })
        self.assertEqual(response.status_code, 302, getattr(response, "context", {}) and response.context["adminform"].form.errors)
        p = Person.objects.get(user__username="EMP050")
        self.assertEqual((p.approver, p.user.email), (self.prof, "new@example.org"))

    def test_person_needs_an_approver(self):
        admin = make_person("ADM", "Admin", approver=self.prof, superuser=True)
        self.client.force_login(admin.user)
        response = self.client.post(reverse("admin:leave_person_add"), {
            "employee_id": "EMP051", "email": "n2@example.org", "is_active": "on",
            "full_name": "No Approver", "joining_date": "2027-02-01", "tracks_leave": "on", "opening_balance": "0",
        })
        self.assertContains(response, "needs an assigned approver")

    def test_pages_render(self):
        admin = make_person("ADM", "Admin", approver=self.prof, superuser=True)
        self.client.force_login(admin.user)
        for name in ["dashboard", "approvals", "report", "import_holidays", "system_status", "admin:index",
                     "admin:leave_person_changelist", "admin:leave_holiday_changelist", "admin:leave_leaverequest_changelist",
                     "admin:leave_emailtemplate_changelist", "admin:leave_adjustment_add", "admin:admin_logentry_changelist"]:
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)
        self.assertEqual(self.client.get(reverse("admin:leave_settings_changelist")).status_code, 302)


class DemoSafety(Base):
    def test_demo_addresses_are_not_emailed(self):
        self.assertTrue(notify.send_email("someone@example.com", "test", "s", "b"))
        self.assertEqual(len(mail.outbox), 0)

    def test_seed_and_golive_reset(self):
        from django.core.management import call_command
        real = User.objects.create_user("admin", "me@gmail.com", "my-own-password-1")
        call_command("seed_demo", "--admin-email", "me@gmail.com", stdout=io.StringIO())
        self.assertTrue(User.objects.get(username="admin").check_password("my-own-password-1"))
        self.assertEqual(Person.objects.filter(user__email__endswith="@example.com").count(), 10)
        out = io.StringIO()
        call_command("golive_reset", "--yes", stdout=out)
        self.assertEqual(LeaveRequest.objects.count(), 0)
        self.assertEqual(Settings.load().accrual_start, date(2027, 1, 1))
        self.assertIn("no approver", out.getvalue())


class HtmlEmails(Base):
    def test_request_email_has_buttons_and_a_text_fallback(self):
        with self.captureOnCommitCallbacks(execute=True):
            req, _ = services.apply(self.emp, self.regular, date(2027, 2, 15), date(2027, 2, 15), FULL,
                                    "Doctor <visit> & tests", False)
        msg = mail.outbox[-1]
        links = notify.decision_links(req)
        self.assertIn(links["approve_link"], msg.body)  # plain-text version keeps the full links
        html, mimetype = msg.alternatives[0]
        self.assertEqual(mimetype, "text/html")
        self.assertIn(f'href="{links["approve_link"]}"', html)
        self.assertIn(">Approve</a>", html)
        self.assertIn(">Reject</a>", html)
        self.assertNotIn(f">{links['approve_link']}<", html)  # the raw link is not shown as text
        self.assertIn("Doctor &lt;visit&gt; &amp; tests", html)  # employee text is escaped
        self.assertIn(">Working days<", html)  # label/value lines become a table
        self.assertIn(">You can also see all pending requests here</a>", html)  # "text: link" lines become one link

    def test_decision_email_links_to_dashboard(self):
        req, _ = services.apply(self.emp, self.regular, date(2027, 2, 15), date(2027, 2, 15), FULL, "x", False)
        with self.captureOnCommitCallbacks(execute=True):
            services.decide(req, True, note="Enjoy")
        html = mail.outbox[-1].alternatives[0][0]
        self.assertIn(">See your dashboard</a>", html)

    def test_edited_wording_still_gets_buttons(self):
        from .models import EmailTemplate
        tpl = EmailTemplate.objects.get(key="new_request")
        tpl.body = "Hi {{ approver_name }}, {{ employee_name }} wants {{ dates }}.\n\n{{ approve_link }}\n{{ reject_link }}"
        tpl.save()
        with self.captureOnCommitCallbacks(execute=True):
            services.apply(self.emp, self.regular, date(2027, 2, 15), date(2027, 2, 15), FULL, "x", False)
        html = mail.outbox[-1].alternatives[0][0]
        self.assertEqual(html.count(">Approve</a>") + html.count(">Reject</a>"), 2)

    def test_password_link_email_has_a_button(self):
        admin = make_person("ADM", "Admin", approver=self.prof, superuser=True)
        self.client.force_login(admin.user)
        self.client.post(reverse("admin:leave_person_changelist"),
                         {"action": "send_password_link", "_selected_action": [self.emp.pk]})
        msg = mail.outbox[-1]
        self.assertIn("E1", msg.body)
        self.assertIn(">Choose your password</a>", msg.alternatives[0][0])

    def test_deleting_a_person_removes_their_login(self):
        admin = make_person("ADM", "Admin", approver=self.prof, superuser=True)
        temp = make_person("TMP", "Temp", approver=self.prof)
        self.client.force_login(admin.user)
        self.client.post(reverse("admin:leave_person_changelist"),
                         {"action": "delete_selected", "_selected_action": [temp.pk], "post": "yes"})
        self.assertFalse(User.objects.filter(username="TMP").exists())
