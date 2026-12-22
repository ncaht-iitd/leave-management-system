# Running the leave system: a guide for the super-admin

You don't need any technical knowledge for anything in this guide. Everything is done in the browser, in the **Manage** panel (the "Manage" link at the top of the site, or `/manage/` after the site address).

Nothing you do here can break the system. If something looks wrong, contact the developer.

---

## Adding a new person

1. **Manage › People › Add person.**
2. Fill in:
   - **Login ID**: what they type to log in, e.g. `EMP012`.
   - **Email**: their leave emails go here.
   - **Name, designation, joining date, contract**: shown on their dashboard.
   - **Takes leave here**: ticked for staff. Untick for professors who only approve.
   - **Approver**: the professor who approves their leave. Required for staff.
   - **Approver** (checkbox): tick for professors, so they can be picked as someone's approver.
   - **Super-admin**: only for people who should manage the system.
3. **Save.** Leave **Set a password** empty.
4. In the People list, tick the person, choose **Email a link to set their password**, click **Go**. They get an email with their login ID and a link to choose a password.

Someone joining mid-month automatically gets part of that month's 2.5 days.

## When someone leaves

Open their name in **People**, untick **Can log in**, save. Don't delete them: their leave history stays in the reports.

## Changing someone's approver

Open their name in **People**, pick a new **Approver**, save. Requests already waiting stay with the old approver; you can decide those yourself (below).

## Deciding a request on a professor's behalf

If a professor is away, open **Approvals** (top of the site). As super-admin you see every pending request and can approve or reject any of them. The record shows it was decided by you.

Professors get one reminder email if they haven't decided within 2 days.

## Correcting a balance

**Manage › Balance corrections › Add.** Pick the person, enter the days (e.g. `1.5` to add, `-1` to remove, in half days), and a reason. The reason is kept with the correction.

## Holidays

The IIT Delhi holidays for 2027 are already loaded. When next year's circular comes out:

1. Copy its table into Excel with the **date** in one column and the **holiday name** in the next. Save as `.xlsx`.
2. **Manage › Holidays › Load from a spreadsheet**, choose the file, and tick **Replace existing holidays** if you're correcting a year that's already there.

You can also add, edit or delete single holidays in **Manage › Holidays**. If a moon-dependent holiday shifts, just edit its date.

## Reports

**Manage › Download a report.** Choose the dates. The Excel file has one row per person (opening balance, credited, days taken by type, closing balance) and a sheet listing every request.

## Changing the rules text, numbers or email wording

- **Manage › Settings**: the rules everyone sees on their dashboard, the 2.5 days per month, how many days in the past leave can be applied for (7), and when reminders go (2 days).
- **Manage › Email wording**: the text of each email. Words in `{{ double braces }}` are filled in by the system; keep them as they are.
- **Manage › Leave types**: rename types or add new ones. "Deducts balance" decides whether days come off the balance.

## Checking that everything works

**Manage › System status** shows whether email is working and when the last weekly backup went out. Use **Send a test email to me** whenever you're unsure.

| You see | What to do |
| --- | --- |
| Green: "Email is working" | Nothing |
| Red: "Email is not working" | The developer has been alerted automatically. Tell staff to tell their professor directly until it's fixed; requests are still recorded and visible under Approvals |
| "No weekly backup in the last 8 days" | Click **Email a backup now**. If that fails too, tell the developer |

**Manage › Change history** lists every change made in the panel: who, what and when.

## If the site is slow or won't open

On the free plan, the first visit after a quiet spell can take up to a minute while the server wakes up. If it still won't open after two minutes, contact the developer; they are alerted automatically too.
