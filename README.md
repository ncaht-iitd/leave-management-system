# Leave Management System

A small web app for a research group of 15–30 people: staff apply for leave, the system checks the rules, and each person's assigned professor approves from an email link. A non-technical super-admin runs it day to day from a Manage panel; the developer is only needed when something technical breaks.

Built with Django and PostgreSQL. Runs free on **Render** (app) + **Neon** (database), sends email through **Gmail's web API**, and is watched by **UptimeRobot**.

- People who run it day to day: read [OPERATOR_GUIDE.md](OPERATOR_GUIDE.md).
- This file is for the developer.

---

## What's where

| Path | What it does |
| --- | --- |
| `leave/rules.py` | The automatic first check on every request (balance, overlap, back-dating, weekends/holidays) |
| `leave/balance.py` | Working-day counting and balances. Balances are calculated, never stored, so no monthly job is needed |
| `leave/services.py` | Apply, approve/reject, withdraw, cancel |
| `leave/notify.py` | Every email; signed one-time approval links. Add new channels (Telegram, phone app) here |
| `leave/email_defaults.py` | Starting email wording (editable later in Manage › Email wording) |
| `leave/gmail_backend.py` | Sends mail over HTTPS via the Gmail API (Render's free plan blocks SMTP ports) |
| `leave/jobs.py` | Reminders, weekly backup, `/health/` for the uptime monitor |
| `leave/reports.py` | Excel report |
| `leave/admin.py` | The Manage panel |
| `leave/migrations/0002_starting_data.py` | Leave types, settings, email wording, IIT Delhi holidays 2027 |
| `leave/management/commands/` | `seed_demo`, `golive_reset`, `setup_superadmin`, `gmail_connect`, `run_jobs` |
| `leave/tests.py` | Automated tests: `python manage.py test leave` |

---

## Run it on your computer

Needs Python 3.12 or newer.

```bash
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                 # DEBUG=true; leave the Gmail values empty
python manage.py migrate
python manage.py seed_demo --admin-email you@gmail.com --admin-name "Your Name"
python manage.py runserver
```

Open http://localhost:8000. Every demo account uses the password `LeaveDemo#2026`:

| Login ID | Who |
| --- | --- |
| `admin` | You, super-admin (also takes leave, approved by Prof. Asha Verma) |
| `PI001`, `PI002` | Prof. Asha Verma, Prof. Rohan Mehta (approvers) |
| `EMP001` … `EMP008` | Staff |

Locally, emails are printed in the terminal instead of being sent; the approve/reject links in them work. Run the tests with `python manage.py test leave`.

---

## Deploy (free)

Do these once, in order. Allow about an hour.

### 1. GitHub
Push this folder to a new **private** repository on your GitHub.

### 2. Database: Neon
1. Sign up at [neon.com](https://neon.com) (no card needed) and create a project. Pick the **Singapore** region (closest to Delhi, and Render's Singapore region below).
2. On the project page, **Connect** › copy the connection string. It looks like `postgresql://…neon.tech/neondb?sslmode=require`. This is `DATABASE_URL`.

### 3. Connect Gmail
The system sends email from your Gmail through Google's API. One-time setup:

1. Go to [console.cloud.google.com](https://console.cloud.google.com), create a project (e.g. "Leave system").
2. **APIs & Services › Library** › search **Gmail API** › Enable.
3. **APIs & Services › OAuth consent screen**: User type **External**. App name "Leave system", your email for support and developer contact. Scopes: skip. Test users: add your Gmail.
4. **Important:** on the same screen, click **Publish app** (status changes from "Testing" to "In production"). Google expires the connection of apps left in Testing after 7 days, which would silently stop all email. You don't need Google's verification: you will see an "unverified app" warning when you connect, which is fine because only you use it.
5. **APIs & Services › Credentials › Create credentials › OAuth client ID** › Application type **Desktop app**. Copy the client ID and client secret.
6. On your computer, in this folder:
   ```bash
   python manage.py gmail_connect --client-id YOUR_ID --client-secret YOUR_SECRET
   ```
   A browser opens. Sign in with the Gmail account that should send the emails, click through the "unverified" warning (Advanced › Go to Leave system), allow **Send email on your behalf**. The terminal prints four `GMAIL_…` values for the next step.

### 4. App: Render
1. Sign up at [render.com](https://render.com) with GitHub (no card needed).
2. **New › Blueprint** › pick your repository. Render reads `render.yaml` and asks for:
   - `DATABASE_URL`: from step 2
   - `SITE_URL`: `https://leave-system.onrender.com` (if Render gives a different name, come back and fix this; it is used in email links)
   - `DEVELOPER_EMAIL`: your email, for error reports and backups
   - `GMAIL_SENDER`, `GMAIL_CLIENT_ID`, `GMAIL_CLIENT_SECRET`, `GMAIL_REFRESH_TOKEN`: from step 3
3. **Apply.** The first build installs everything, creates the tables and loads the IIT Delhi 2027 holidays. When it shows **Live**, open the address.

From now on, every push to the main branch redeploys automatically.

### 5. Create your super-admin account
Render's free plan has no shell, so run this from your computer against the Neon database:

```bash
DATABASE_URL="postgresql://…your Neon string…" python manage.py setup_superadmin --id admin --email you@gmail.com --name "Your Name"
```
(Windows PowerShell: `$env:DATABASE_URL="…"; python manage.py setup_superadmin …`)

Log in on the live site, open **Manage › System status** and click **Send a test email to me**.

### 6. Monitoring: UptimeRobot
1. Sign up at [uptimerobot.com](https://uptimerobot.com) (free) and install its phone app if you want push alerts.
2. **New monitor**: type **Keyword**, URL `https://<your-site>/health/`, keyword `LMS-OK`, alert when the keyword is **not** present, every 5 minutes.

This one monitor does three jobs: it keeps the free server awake (it sleeps after 15 minutes without visitors), it runs the hourly chores (reminders, weekly backup), and it alerts you when the site is down **or** email has stopped working (the page then says `LMS-PROBLEM` instead of `LMS-OK`).

---

## Demo now, real use from 1 January 2027

For a demo before go-live, load the dummy people into the live database:

```bash
DATABASE_URL="…" python manage.py seed_demo --admin-email you@gmail.com --admin-name "Your Name"
```
This credits leave from 1 October 2026 so balances aren't zero in December. Demo people have `@example.com` addresses; the system skips emailing those (they show as "Not sent: demo address" in Manage › Emails sent). To show approving, log in as `PI001` or `PI002` with the demo password and use **Approvals**. Your own account keeps the password you set in step 5.

Before real use:

```bash
DATABASE_URL="…" python manage.py golive_reset --yes
```
This deletes all requests and demo people and credits leave from 1 January 2027. Holidays, settings and wording stay. It lists anyone left without an approver (for example you, if the demo professor approved your leave). Then add the real people in Manage › People and send them password links.

---

## What reaches you, and what to do

| You get | Meaning | Usually |
| --- | --- | --- |
| UptimeRobot: monitor down, page unreachable | Render or Neon is down, or a deploy failed | Check Render's dashboard (Events, Logs). A failed deploy keeps the previous version running |
| UptimeRobot: keyword `LMS-OK` missing | The site is up but the last email failed | Manage › System status shows the error. "Gmail sign-in failed" → rerun `gmail_connect`, paste the new `GMAIL_REFRESH_TOKEN` into Render › Environment |
| Email "[Django] ERROR …" | A page crashed for someone | The email has the full error. Fix, push, Render redeploys |
| Weekly backup email | Normal. Keep them | — |

Checks run hourly, so a recovered problem clears from `/health/` within an hour.

## Restoring a backup

Each weekly email has `leave-backup-DATE.json`. To restore into an empty database (a new Neon project, say):

```bash
export DATABASE_URL="…new database…"
python manage.py migrate
python manage.py flush --no-input        # empties the starting data so the backup can replace it
python manage.py loaddata leave-backup-DATE.json
```
People keep their passwords (the file holds password hashes, not passwords; don't forward it).

## Moving to paid hosting

No code changes. On Render, change the service's instance type to a paid one (stays awake, faster). On Neon, upgrade the plan; the connection string stays the same. Keep UptimeRobot for alerts.

## Phase 2 notes

- All leave logic is in `services.py`/`rules.py`/`balance.py`, independent of the web pages, so a phone app can call the same functions through an API (Django REST Framework fits).
- Add push notifications as another function in `notify.CHANNELS`.
- Attendance (GPS punch in/out within 50 m) would be a new app with its own models, reading holidays and approved leave from this one.
