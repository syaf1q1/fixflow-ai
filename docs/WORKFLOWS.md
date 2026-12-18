# Workflows – Routing, Tickets and Contractors

This document answers the trainer's four suggestions on the approved proposal:

| # | Trainer's suggestion | Where it is answered |
|---|---|---|
| 1 | Keep the resident complaint channel (Telegram) | Section 1 – unchanged; two commands added |
| 2 | The AI agent sorts each complaint into: direct reply by policy, channel to JMB staff, or needs approval | Section 2 |
| 3 | A ticket/case monitoring screen for JMB staff | Section 3 |
| 4 | Decide how contractors work: JMB-appointed (common area) and owner-appointed (private renovation) | Section 4 |

The main rule stays the same: **code decides, AI explains, people approve.** The AI only *suggests* a route.
Code in `backend/app/ai/routing.py` makes the final choice, and code can only make a route safer, never riskier.

---

## 1. Resident channel (Telegram, unchanged)

Residents keep using the Telegram bot. Commands:

| Command | What it does |
|---|---|
| `/start` | Register: **Share my phone number** after confirming the office's email link (FR-47), or unit number + one-time code |
| _(any text or photo)_ | Make a complaint or ask a question |
| `/status` | See own tickets and their status |
| `/renovate` | **New.** Apply for a private renovation by the owner's own contractor (Section 4.2) |
| `/book`, `/bookings`, `/cancel BK-…` | **New (Day 8).** Book a facility (hall, BBQ, court, pool …), see and cancel your bookings (FR-42). **Day 10:** in plain words with the AI booking assistant; `/stop` ends it; a receipt photo with the caption `BK-…` (FR-48) |
| `/fees`, `/announcements`, `/contact` | **New (Day 10).** Unit balance, the office's latest announcements, the property's guardhouse and office (FR-49) |
| `/staff <ticket no>` | **New.** "This answer did not help, I want a person." Moves an auto-replied ticket to staff |
| `1` / `2` | **New.** After a ticket is closed: "is it fixed?" `1` = yes; `2` (or `2 <what is wrong>`) = not fixed, which reopens the ticket for staff (7 days, at most 2 reopens) |

**No commands needed (FR-50):** residents can also just write, or send a **voice note** (written down by the AI and shown back as "I heard: …"): "my tickets", "book BBQ this Saturday evening for 15", "berapa yuran saya", "guardhouse number", "cancel BK-000012". Problems, emergencies and rule questions always stay complaints.

Every message gets a ticket number, for example `FF-000123`, so the resident and the office talk about the same case.

**Registration by email and phone (FR-47):**

```text
Office adds the resident (name, email, phone, unit, owner/tenant) on the Residents page
    → Resident gets a one-time email link (7 days) and confirms the details
    → In Telegram: /start → "Share my phone number"
    → The bot matches the phone to the confirmed profile → linked to the unit and property
Moved out → bot access ends, future bookings cancelled, tickets kept
```

**AI booking assistant (FR-48):**

```text
Resident: "/book BBQ this Saturday evening for 15"
    → AI calls tools only: list_facilities → find_free_times (code works out free slots)
    → Resident picks a time → AI calls make_booking → CODE checks hours, closures,
      capacity, guests, slots and the resident's property, then saves it
    → Booking card (ID, facility, date, time, guests, fee, deposit, status) from code
    → Staff confirm (if needed) → resident pays and sends the receipt photo (caption BK-…)
    → Staff mark paid; after the event refund or keep the deposit (reason sent)
    → Reminder the day before
```

---

## 2. The three routes (AI triage)

```
                       ┌─────────────────────────┐
 Telegram message ───► │ mask personal data      │
                       │ AI: type, urgency,      │
                       │ location, request type, │
                       │ suggested route         │
                       │ code: emergency rules   │
                       │ RAG: house rules        │
                       │ code: final route ◄─────┼── routing.py
                       └───────────┬─────────────┘
           ┌───────────────────────┼────────────────────────┐
           ▼                       ▼                        ▼
  A. DIRECT REPLY          B. JMB STAFF              C. NEEDS APPROVAL
  (by house rules)         (ticket for action)       (JMB must decide)
  Bot answers at once,     Bot sends a fixed         AI drafts a reply; staff
  quoting the rule.        "received, FF-000123"     edit and approve/reject
  Ticket closed as         message. Staff handle     before anything is sent.
  "auto_replied".          it and assign a JMB
                           contractor if needed.
```

### A. Direct reply following policy (`auto_reply`)
For questions the house rules already answer, and for faults that the rules say are the owner's own job.

- Examples: *"What time does the pool close?"* (Rule 4.1), *"Can my contractor work on Sunday?"* (Rule 1.1),
  *"My kitchen tap is leaking"* (Rule 7.1: repairs inside a unit are the owner's responsibility).
- The bot replies at once. The reply **always quotes the rule** and ends with
  *"Not what you need? Type /staff FF-000123 to reach the office."*
- Staff can still see every auto-reply in the monitoring screen (tab "Auto-replied") and check it.

Code allows `auto_reply` **only if all** of these are true:
1. The AI worked and is not an emergency (no emergency rule matched).
2. Urgency is `low` or `normal`.
3. A house rule was found by the RAG search (there is a rule to quote).
4. The resident is asking about a rule, **or** reporting a fault inside their own unit.
5. No "needs inspection" words, such as a ceiling leak or water from the unit above (it might be common property).
6. No "needs a decision" words, such as compensation, refund, deposit or lawyer.

If any check fails, the route becomes `staff` or `approval`. The reasons are saved and shown to staff.

### B. Channel to JMB staff (`staff`)
For problems someone has to go and fix or check.

- Examples: broken corridor light, lift not working, rubbish not collected, a leak from the ceiling, a security issue.
- **All emergencies go here**, at the top of the queue, and the bot also sends the guardhouse number at once.
- If the AI fails or is down, the ticket goes here as `not_sorted` (nothing is lost).
- If the house rules do not answer a question, it comes here and staff reply themselves.
- The bot only sends a fixed acknowledgement written in code. It never sends an AI text without a person checking it.
- **Many residents, one problem (FR-30, Day 7).** When a new common-area report is about the same problem as an open
  ticket (for example ten reports of the Block B garbage room), code finds open tickets of the same type from the
  last 48 hours and the AI picks the one that is the same problem in the same place, or none. The report is joined
  (`linked`): the resident gets that ticket's number, and every update (assigned, started, done, staff messages,
  closed) goes to everyone who reported it. Staff see one ticket "reported by N" and can unlink a wrong match.
  Problems inside a unit, rule questions and approvals are never joined. A new report of a higher urgency ("someone
  is trapped") raises the main ticket's urgency.

### C. Requires approval (`approval`)
For anything where the JMB makes a decision, spends money or takes a side.

- Examples: renovation applications, asking for an exception (*"special permission to renovate on Sunday"*),
  compensation or refund claims, deposit refunds, disputes between neighbours, threats of legal action.
- The AI drafts the reply. Staff edit it and approve or reject it. Only then does the bot send it (LangGraph interrupt).

### Who decides what

| Step | Done by |
|---|---|
| Type, urgency, location (common area / own unit), request type, suggested route | AI (structured output) |
| Emergency | Code rules (raise only) |
| Final route | Code (`routing.py`), using the AI's suggestion plus the safety checks above |
| Reply on route A | AI wording, but only with a quoted rule; logged and visible to staff |
| Reply on routes B and C | A person (staff) |

---

## 3. Ticket monitoring screen (JMB staff)

The home page of the staff website (`frontend/app/pages/index.vue`).

### Layout
```
┌───────────────────────────────────────────────────────────────────────────────┐
│ [ Open 14 ]  [ Emergency 1 ]  [ Waiting approval 3 ]  [ Overdue 2 ]  [ Auto-replied today 9 ] │
├───────────────────────────────────────────────────────────────────────────────┤
│ Tabs: All | Needs approval | Staff tickets | Auto-replied | Renovations         │
│ Filters: status ▾  urgency ▾  type ▾  block ▾  contractor ▾  date ▾  [search FF-…] │
├──────────┬────────┬──────────┬───────────┬────────┬────────────┬──────────┬────────────┬────────┤
│ Ticket   │ Age    │ Due      │ Urgency   │ Type   │ Where      │ Route    │ Status     │ Assigned │
│ FF-000131│ 12 min │ 48 min   │ EMERGENCY │ lift   │ Block B    │ staff    │ open       │ –        │
│ FF-000127│ 2 d    │ OVERDUE  │ normal    │ elec.  │ A, L3 corr.│ staff    │ assigned   │ Kilat Sdn│
│ FF-000129│ 3 h    │ –        │ low       │ renov. │ A-12-03    │ approval │ waiting_app│ –        │
└──────────┴────────┴──────────┴───────────┴────────┴────────────┴──────────┴────────────┴────────┘
```

- **Sort order:** emergencies first, then overdue tickets, then by due time (the ticket number breaks ties).
  The database sorts and counts ALL matching tickets, then sends one page (FR-35, `backend/app/paging.py`):
  each board column shows 5 tickets per page with its total; an expanded column or a filtered list shows
  "Showing 21–40 of 247" with 10, 25, 50 or 100 rows per page. An old open emergency is always on page 1.
- **Due time (SLA)** is set by urgency (mock targets, can be changed in settings):

  | Urgency | First action within |
  |---|---|
  | emergency | 1 hour |
  | high | 24 hours |
  | normal | 3 days |
  | low | 7 days |

  A ticket past its due time turns red as **OVERDUE**. The calculation is in `backend/app/sla.py`.
  The due time is saved on the ticket, because the clock can restart: a resident's `/staff` request starts it
  again, and a joined report that raises the urgency (FR-30) makes the ticket due within the new limit from that
  report, never later than it already was. Found in the phone check on 15 Dec: a day-old "high" lift ticket that
  got a "trapped" report kept its old 24-hour due time.
- The list refreshes every 30 seconds (simple polling; no live connection needed for one condo).
- Resident text is shown with `{{ }}` only (escaped). Never `v-html`.

### Ticket page
- Complaint text, photo, unit and block (no phone or IC shown).
- AI result: type, urgency, location, suggested route, final route **and the reasons** (for example
  "auto_reply blocked: ceiling leak needs inspection").
- Draft reply: edit, approve, reject (routes A and C).
- Assign a contractor from the JMB panel, filtered by trade (route B, common area).
- **Timeline:** every event with time and who did it (created, AI sorted, routed, approved, assigned, contractor
  updates, closed). Stored in `complaint_events`.

### Management company and JMBs (FR-45)
| Role | Sees | Does |
|---|---|---|
| Manager (management company) | Every property; Portfolio is the home page | Runs properties, contracts the panel companies, adds JMB admins and managers |
| JMB admin | Their own property (or properties) | Accounts for staff and contractors, fees settings, audit log |
| Staff | The properties they were given | Tickets, contractors' jobs, fees, bookings, maintenance |
| Contractor | Their company's jobs, in the properties it is contracted for | Accept, start, finish |

### Several properties (FR-44)
- Admins: Office ▾ → **Properties** – add a property (condominium or serviced apartments), make its units, give staff
  access, deactivate or archive it. The overview shows units, open and escalated tickets and staff per property.
- Everyone with more than one property sees a **switcher** in the top bar; the banner shows the selected property.
  Every page (tickets, stats, units, maintenance, fees, bookings, water) shows only that property.
- A resident's property comes from their unit, so their complaints, bookings and messages stay in it.

### Responsible staff, escalation and unit history
- On the ticket page staff choose the **responsible staff member** (emailed; shown on the board card; "Only my
  tickets" filter) and can **escalate** with a reason. An open ticket past its due time is escalated once by itself.
  The managers (admins) get an email; the timeline shows the reason, who was told and when (FR-37).
- **Units** in the top bar: every ticket from one unit, with the place, who is responsible, the repair note and
  repeated problems inside the unit (FR-38). "unit history" on a ticket page opens it for that unit.

### Scheduled maintenance and fees
- **Maintenance:** register an asset (what, where, contractor, checklist, every N days, first date). On the date a
  ticket with a job appears for the contractor (normal steps); staff close it after checking. History per asset (FR-39).
- **Fees:** pick the month → Issue invoices → record payments as they come in; the tiles show billed, collected and
  outstanding. Reminders go to each unit's billing email on the 25th and after the cutoff (FR-40, FR-41).

### Stats page
- **Stats** in the top bar (staff and admin): the last 7, 30 or 90 days in numbers – reports per day, by type,
  route, urgency and block; how many tickets were closed within the target time; what residents answered to
  "is it fixed?"; jobs per panel contractor; AI calls and cost. Counts only, no resident details.
- Filters (FR-36): any date range, block, type, urgency, status and contractor. Every number follows them and says
  which date it counts by. **Download CSV** gives every matching ticket for a management report; **Print / PDF**
  prints the page with its charts.

### Ticket status

```
new ─► not_sorted ─┐
   ├─► auto_replied ──(/staff)──► open
   ├─► open ─────────────────────► assigned ─► in_progress ─► done ─► closed ─(resident: 2 = not fixed)─► open
   ├─► linked (joined to an open ticket with the same problem; closes with it) ─► closed
   └─► waiting_approval ─► approved ─► (assigned … if work is needed) ─► closed
                        └► rejected (reply sent with the reason)
```

`closed` is set by staff after checking the work. The bot tells the resident at `assigned`, `done` and `closed`.
With `closed` the bot asks "is it fixed?". `2` reopens the ticket (status `open`, new due time, "Reopened" on the
board); a job that was not finished when the ticket closed is `cancelled`, so staff can send a contractor again.

---

## 4. How contractors work

Malaysian strata practice: the **JMB/MC maintains common property** with contractors it appoints and pays from the
maintenance fund. **Each owner looks after their own unit** and may hire any contractor, but renovation needs the
management's permission first. HuniOne handles both, in different ways.

### 4.1 JMB-appointed contractors (common area)
For: lifts, corridor lights, common pipes, pool, gates, cleaning, guarding.

| Step | Who | Where |
|---|---|---|
| 1. Resident reports the problem | Resident | Telegram |
| 2. AI sorts it; location = common area; route = staff | AI + code | Backend |
| 3. Staff pick a contractor from the **JMB panel**, filtered by trade | Staff | Website |
| 4. Contractor accepts, goes on site, marks `in_progress`, then `done` with a note and photo | Contractor | Website (own login, sees only own jobs) |
| 5. (Should have) If the contractor's quote is above the limit (mock: RM 1,000), the job needs approval first | JMB manager | Website |
| 6. Staff check the work and close the ticket; the bot tells the resident | Staff | Website → Telegram |

- The JMB panel lists each company, its trade (plumbing, electrical, lift, …) and whether it is active.
  Only admins add companies to the panel.
- A contractor account is a website login with role `contractor`. It never sees resident names or phone numbers,
  only the block (common-area jobs) and the job note.

### 4.2 Owner-appointed contractors (private unit)
For: work inside a unit (repairs, renovation, kitchen, tiles, air-conditioning).

**Case 1 – a fault inside the unit** (for example a leaking kitchen tap)
- Route A: the bot replies with Rule 7.1: inside the unit is the owner's job, and they may hire their own contractor.
- If the job means hacking walls, changing pipes in the wall or renovating, the reply tells them to use `/renovate`.
- If it might not be the owner's fault (ceiling leak, water from the unit above, wall cracks), code sends it to
  **staff for an inspection** instead (route B). After the inspection staff decide who repairs it.

**Case 2 – renovation application** (`/renovate`, always route C: approval)

| Step | Who | Detail |
|---|---|---|
| 1. Apply in Telegram | Owner | Work description, contractor company name, start and end date, number of workers |
| 2. Check the dates | **Code** (`backend/app/renovation.py`) | Start at least 7 days away (Rule 1.2); end after start; at most 90 days (Rule 1.5) |
| 3. Summarise and flag problems | AI | Plain summary for staff, with the rules that apply (Rules 1.1–1.5) |
| 4. Approve or reject | JMB staff | Website, Renovations tab |
| 5. Permit sent | Bot | Permit number + reminder: working hours (Rule 1.1), deposit paid at the office (Rule 1.3) |
| 6. Workers enter | Guard | Show the permit number at the guardhouse (Rule 1.4); staff can search the permit on the website |
| 7. Finish | Owner → staff | Owner reports finished; staff inspect common areas; deposit refund is an approval step |

- The owner's contractor **does not get a website login**. The JMB does not manage or pay them; it only gives
  permission and checks that house rules are followed.
- Payments (deposit) happen at the office. HuniOne only records "deposit paid: yes/no" (no payments in the system).

### Summary

| | JMB-appointed | Owner-appointed |
|---|---|---|
| Area | Common property | Inside the unit |
| Who chooses and pays | JMB (maintenance fund) | Owner |
| Website login | Yes (role `contractor`) | No |
| HuniOne's job | Assign, track, close the ticket | Give permission (permit), check rules, track deposit |
| Route | B (staff) | A (reply by Rule 7.1) or C (renovation approval) |

---

## 5. What the code checks (tests)

| Check | File | Test |
|---|---|---|
| Emergencies always go to staff | `app/ai/routing.py` | `tests/test_routing.py` |
| No auto-reply without a quoted rule | `app/ai/routing.py` | `tests/test_routing.py` |
| Ceiling / upstairs leaks → staff inspection | `app/ai/routing.py` | `tests/test_routing.py` |
| Money / legal words → approval | `app/ai/routing.py` | `tests/test_routing.py` |
| Permission requests → approval | `app/ai/routing.py` | `tests/test_routing.py` |
| Due time and overdue, queue order | `app/sla.py` | `tests/test_sla.py` |
| Renovation date rules | `app/renovation.py` | `tests/test_renovation.py` |
| AI route accuracy on the test set | `eval/test_complaints.jsonl` (`route`, `location`) | `python -m app.ai.evaluate`: 35/35 routes (docs/TESTING.md) |
