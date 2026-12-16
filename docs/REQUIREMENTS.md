# Requirements – FixFlow AI

Each requirement has an ID so tests and the demo can point to it. **Priority:** M = must have, S = should have
(cut first if time runs out, in the order given in `../FixFlow_Build_Plan.md`).

## 1. Users and roles

| Role | Uses | Can do |
|---|---|---|
| Resident | Telegram bot | Register, make complaints, send photos, check status, ask house-rule questions, apply for renovation |
| Staff (JMB office) | Website | Monitor all tickets, approve or reject decisions, assign JMB contractors, review renovations |
| JMB contractor | Website | See only their company's jobs, update job status (owner-appointed contractors get no login) |
| Admin | Website | Manage staff accounts, the JMB contractor panel and registration codes |

## 2. Functional requirements

### Resident (Telegram bot)
| ID | Requirement | Priority |
|---|---|---|
| FR-01 | A resident registers with `/start`, their unit number and a one-time code from the management office. A code works once only. | M |
| FR-02 | A registered resident sends a complaint as text, in Malay, English or both. | M |
| FR-03 | A resident can attach one photo to a complaint. | S |
| FR-04 | `/status` shows the resident their own complaints and the status of each. | M |
| FR-05 | The resident receives the approved reply and status changes in Telegram. | M |
| FR-06 | An unregistered Telegram user can only register; every other command is refused. | M |
| FR-07 | Every message gets a ticket number (FF-000123) that the resident sees. | M |
| FR-08 | `/staff FF-000123` sends one of the resident's own auto-replied tickets to staff. | M |
| FR-09 | `/renovate` lets an owner apply for private renovation (work, contractor company, dates, workers). | M |

### AI workflow
| ID | Requirement | Priority |
|---|---|---|
| FR-10 | The AI sorts each message: type (plumbing, electrical, lift, security, cleanliness, facilities, noise, renovation, other), urgency (low, normal, high, emergency), location (common area, own unit, unknown) and request type (report problem, ask rule, request permission, other). | M |
| FR-11 | Fixed rules in code mark fire, flooding, gas leak, electric shock and someone trapped in a lift as **emergency**, whatever the AI says. Rules can only raise urgency, never lower it. | M |
| FR-12 | House-rule questions are answered from the house rules document only, quoting the rule used. If nothing matches, the answer is "not found in house rules". | M |
| FR-13 | The AI drafts a reply to the resident and a job note for the contractor. | M |
| FR-14 | Each message takes one of three routes (docs/WORKFLOWS.md): **direct reply** by house rules, **JMB staff** ticket, or **needs approval**. The AI suggests the route; code decides it. | M |
| FR-14a | Direct reply only when a house rule is quoted, urgency is low or normal, it is a rule question or an own-unit fault, and there are no inspection words (ceiling leak, water from above). | M |
| FR-14b | Emergencies and AI failures always go to staff. Permission requests and money or legal words always need approval. Code can only make a route safer. | M |
| FR-14c | On the staff and approval routes, the bot sends only fixed messages from code or text a staff member approved. | M |
| FR-15 | Names, phone numbers, emails and IC numbers are removed from the text before it is sent to the AI. | M |
| FR-16 | If the AI is slow or unavailable, the complaint is still saved and shown to staff as "not sorted". | M |

### Staff and contractor website
| ID | Requirement | Priority |
|---|---|---|
| FR-20 | Staff and contractors log in with email and password; new accounts must verify their email. | M |
| FR-21 | **Monitoring screen:** counts (open, emergency, waiting approval, overdue, auto-replied today), tabs by route, filters, and a table sorted emergencies first, then overdue, then due time. The board shows four columns: Open, In progress, Needs approval and Closed (the latest 20 closed tickets, newest first; Filters → Closed lists them all). | M |
| FR-21a | Each ticket has a due time from its urgency (emergency 1 h, high 24 h, normal 3 days, low 7 days); late tickets show as overdue. | M |
| FR-21b | The ticket page shows the AI result, the final route with reasons, and a timeline of every event. | M |
| FR-22 | Staff can see the AI suggestion, edit it, approve it or reject it. | M |
| FR-23 | Staff assign a common-area ticket to a company on the JMB contractor panel, filtered by trade. | M |
| FR-24 | A JMB contractor sees only their company's jobs and updates them (accepted, in progress, done, with a note and photo); staff verify and close. | S |
| FR-24a | A contractor quote above the limit (mock RM 1,000) needs approval before work starts. | S |
| FR-25 | Every view and action is recorded in an audit log. | M |
| FR-26 | Renovation applications: code checks the dates and workers (Rules 1.2, 1.4, 1.5); the AI summarises; staff approve or reject; the bot sends a permit number. | M |
| FR-27 | Staff can search a permit number (guardhouse check) and mark the deposit paid or refunded (no payments in the system). | S |
| FR-28 | Staff can log a complaint that came by phone, at the counter or from the guardhouse (for when Telegram cannot be used). It gets a ticket number and the same AI and code rules, is not linked to a Telegram account, and the bot sends nothing about it. Added on Day 7. | S |
| FR-29 | When staff assign a job, the contractor company's logins get an email (ticket, type, urgency, where, due time, but no resident details), and each job shows its due time, marked OVERDUE when late. For an emergency the office also phones the contractor. Added on Day 7. | S |
| FR-30 | When residents report the same common-area problem, the AI joins the new report to the open ticket (code first finds open tickets of the same type from the last 48 hours). The resident gets that ticket's number and every update; staff see one ticket "reported by N"; staff can unlink a wrong match. Problems inside a unit are never joined. Added on Day 7. | S |
| FR-31 | Forgot password: the login page emails a one-time link (30 minutes, at most 3 per hour per address) to choose a new password, with the same answer whether or not the email has an account. The admin can change an account's email; the new address must be verified before the account logs in again. The test accounts can be moved to addresses in one real inbox (`DEMO_INBOX`, `python -m app.demo_emails`). Added on Day 7. | S |
| FR-32 | Job emails, as text plus a designed HTML version (FixFlow header, details table, one button): the contractor company gets "new job", "overdue" (once, when the due time passes and the job is not done), "closed – thank you" or "cancelled" when staff close the ticket; the staff member who assigned the job gets "accepted", "started", "finished" (with the contractor's note) and the same overdue reminder. No resident details in any email; a mail error never undoes the work. Added on Day 7. | S |
| FR-33 | Resident feedback and reopen: when staff close a ticket, the bot asks "Is the problem fixed? Reply 1 = Yes / 2 = Not fixed" (Malay and English). "1" saves 👍. "2" (with an optional reason, e.g. "2 air masih bocor") saves 👎 and reopens the ticket for staff with a new due time; a joined resident reopens the main ticket. Only the resident's own ticket closed in the last 7 days counts, at most 2 reopens per ticket (then the office calls), and a normal sentence is never taken as an answer. Unfinished jobs on a closed ticket become "cancelled", so a reopened ticket can get a new contractor. The board shows "Reopened" and 👍/👎, and the Closed column shows the % fixed over 30 days. Added on Day 7. | S |
| FR-34 | Stats page for staff and admin (last 7, 30 or 90 days): reports received per day, by type, route, urgency, block and channel; share answered by the AI with a house rule; tickets closed within the target time and the typical (median) time to close per urgency; residents who said "fixed"; jobs per JMB panel contractor (finished, open, cancelled, went overdue); AI calls, failures, speed and cost per report. Counts only, no resident details; opening the page is audited. Added on Day 7. | S |
| FR-35 | Server-side pages (improvement guide, item 1): the database filters and sorts ALL matching tickets (emergencies, then overdue, then the soonest due time, ticket id last) before cutting out a page, so an old open emergency is always on page 1. Each board column (Open, In progress, Needs approval, Closed) has its own pages of 5 with its total; an expanded column or a filtered list shows "Showing 21–40 of 247", Previous, Next, page numbers and 10/25/50/100 rows. Contractor jobs (open and finished), accounts, renovations and the audit log have the same pages, and filters stay when the page changes. Added on Day 7. | M |
| FR-36 | Stats filters and exports (improvement guide, item 2): any date range (or the last 7, 30 or 90 days) and block, type, urgency, status and contractor filters, applied to every total, chart and table on the Stats page and to the export; each number says whether it counts by report, closing or answer date. "Download CSV" sends every matching ticket (not one page) with the period and filters at the top, and no names, units, phone numbers or complaint text; "Print / PDF" prints the page with its charts (the browser's "Save as PDF"). Exports are audited. Added on Day 7. | S |
| FR-37 | Responsible staff and escalation (improvement guide, item 4): one staff member is responsible for each ticket, also while a contractor works (shown on the board, "Only my tickets" filter, an email to the new person); staff escalate by hand with a reason; an open ticket that passes its due time is escalated automatically ONCE (checked every 5 minutes). The managers (admin accounts) get an email; the reason, who was told and when are in the timeline. Added on Day 8. | S |
| FR-38 | Unit history (improvement guide, item 11): staff search a unit (A-12-03) and see every ticket reported from it, newest first: the problem and whether it was inside the unit or in a common area, who is responsible (owner or JMB contractor), the contractor's repair note, status, closing date, reopens and the resident's answer. Joined reports link to the main building ticket; the same problem inside the unit twice in 90 days is flagged as repeated. No names or past residents' messages are shown. Added on Day 8. | S |
| FR-39 | Scheduled preventive maintenance (guide item 8): staff register assets (pool, gym, lift, landscaping, cleaning, water tank …) with a location, a JMB panel contractor, a checklist, an interval and the first service date. On the date the backend makes ONE visit (never twice for a date): a ticket ("Scheduled maintenance") with a job for the contractor, who follows the normal Accept → Start → Done steps; staff check and close. Each asset keeps its service history (notes, photo, late and missed visits) and next date; schedules can be paused. Added on Day 8. | S |
| FR-40 | Maintenance fees (guide item 5): one invoice per unit and month at the monthly fee; staff record payments (cash, transfer, cheque, card, with a reference); each invoice is paid, partly paid or unpaid; the month shows billed, collected, outstanding (tunggakan) and the collection rate, a paid / partly paid / unpaid bar, totals per block, a paged invoice list and a CSV collection report. Online payment is not included. Added on Day 8. | S |
| FR-41 | Billing reminders (guide item 7): to each unit's billing email (set by staff) on the reminder day (25th) and, if still owed, the day after the cutoff (28th) at 8 AM. The balance is read again just before sending; settled invoices are skipped; each reminder is sent once; failed emails are retried on the next run. Settings (admin): fee, reminder day, cutoff day (at most the 28th, so every month has the follow-up day) and hour. Added on Day 8. | S |
| FR-42 | Facility bookings (guide item 9): residents use the bot – /book (list and hours), /book hall 20/12/2026 18:00, /bookings, /cancel BK-000012. Code checks opening hours, the slot grid, past times, 60 days ahead, double bookings and maintenance closures. A facility holds a set number of confirmed bookings per slot (1 = exclusive): two residents may ask for one hall slot but only one can be confirmed; after a cancellation the slot is free again. Staff confirm or reject (with a reason) on the Bookings page and the resident is told on Telegram; staff set hours, slot length, capacity, approval and closures. Added on Day 8. | S |
| FR-43 | Water bills (guide item 6): only where the JMB manages water (admin setting; where residents pay the water company directly no JMB water bill is made). Staff enter the meter reading; code calculates the use (current – previous, the previous comes from last month) and the charge (first 20 m³ at RM 0.57, then RM 1.03, at least RM 6 – configurable). No use, or more than double the recent average, is flagged; a flagged draft needs a note before it is issued. Drafts can be corrected with a reason (old and new reading kept); issued bills cannot change. Added on Day 8. | S |

## 3. Non-functional requirements

| ID | Area | Requirement |
|---|---|---|
| NFR-01 | Access | Every request is checked on the server: a resident sees only their own complaints, a contractor only their own jobs. |
| NFR-02 | Passwords | Stored hashed with bcrypt; the account locks for 15 minutes after 5 wrong tries. |
| NFR-03 | Input | All input is validated on the server: complaint text up to 2,000 characters; photo JPEG/PNG up to 5 MB. |
| NFR-04 | SQL | Only parameterised queries; user text is never joined into SQL. |
| NFR-05 | Prompt injection | Complaint text is treated as data, never as instructions. A trick message must not change the type, urgency or reply. |
| NFR-06 | Telegram | The webhook only accepts requests carrying Telegram's secret token. |
| NFR-07 | Secrets | API keys, the bot token and database passwords live in `.env` only, never in Git. |
| NFR-08 | Load | A request limit per resident (Redis). A Locust test records how many users the system handles. |
| NFR-09 | Privacy | The database is not reachable from the internet. Closed complaints are deleted after 12 months (PDPA 2010). |
| NFR-10 | Cost | Every AI call logs tokens, time and cost; the cost per complaint is reported. Optional: each complaint's AI workflow is traced in Langfuse (one trace per ticket, masked text only, off without keys). |
| NFR-11 | Configurable | The AI model is chosen in `.env`, so two models can be compared without changing code. |

## 4. Out of scope (for the one-week build)

- The AI does not analyse photos (photos are stored for staff only).
- One condo only; no multi-condo support.
- No payment, booking or visitor management (renovation deposits are paid at the office and only marked as paid).
- Owner-appointed contractors have no accounts; the JMB only gives the permit.
- No mobile app; residents use Telegram.

## 5. Acceptance: the demo must show

1. A resident registers in Telegram and makes a complaint.
2. The complaint appears on the website, sorted, with a draft reply.
3. All three routes: a rule question is answered at once with the rule quoted; a broken corridor light becomes a
   staff ticket assigned to a JMB contractor; a renovation application waits for approval and gets a permit.
4. The monitoring screen shows the tickets, due times and the timeline.
5. One hard case: an emergency ("someone stuck in the lift") jumps to the top, or a trick message has no effect.
