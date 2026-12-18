# HuniOne improvement guide

**Roadmap for condominium management · 16 December 2026**

HuniOne already handles Telegram complaints, AI triage, contractor jobs, resident feedback, renovations and reporting for one condominium. This guide turns the handwritten ideas into **12 improvements across five development phases**.

**Start with ticket pagination.** HuniOne currently selects up to 200 recent complaints before sorting them by urgency. An older open emergency can fall outside that selection. Fix the ordering and pagination together so the first page shows the work that needs attention most.

Use the checkboxes to track implementation. Mark an item complete after its **Test** passes. **Partial** means some of the functionality exists. **New** means the proposed module is outside the original one-week build. All schedules, names and amounts below are examples.

## Development plan

| Phase | Improvements | Priority | Estimated complexity |
| --- | --- | --- | --- |
| 1 | [Pagination, dashboard filters and exports](#a-dashboard-and-reporting) · 1–2 | High | Low to medium |
| 2 | [Multiple properties, staff and escalation](#b-properties-and-staff) · 3–4 | High | High |
| 3 | [Resident registration and unit history](#e-residents-and-unit-history) · 10–11, [Telegram media](#f-telegram-and-ai) · 12 | High | Medium to high |
| 4 | [Preventive maintenance and bookings](#d-maintenance-and-facilities) · 8–9 | Medium | Medium to high |
| 5 | [Collections, water billing and reminders](#c-finance-and-billing) · 5–7 | Medium | High |

Complete property access controls before introducing bookings or billing. Two properties may both have a unit called `A-01-03`. Their residents, tickets, reservations and invoices must stay separate.

## A. Dashboard and reporting

### 1. Pagination · Done (16 Dec 2026, FR-35)

Ticket Board columns already have page controls. They only page through records the server has returned.

- [x] Filter and sort the full matching set on the server before selecting a page. Keep emergencies first, followed by overdue tickets and the soonest deadlines. Use a stable ticket ID to break ties.
- [x] Add Previous, Next, page numbers and a result count such as **Showing 21–40 of 247**. Keep compact board pages and offer 10, 25, 50 or 100 rows in expanded lists.
- [x] Apply pagination to contractor jobs, accounts, renovations and audit logs. Preserve filters when moving between pages.

**Test** — Create 201 demo tickets with the oldest one still open as an emergency. Confirm it appears first. Check that each matching ticket appears exactly once across the pages while the data stays unchanged.

**Result** — Passing: `backend/tests/test_paging.py` (5 tests) and a browser check on 16 Dec 2026. See [TESTING.md](TESTING.md).

### 2. Dashboard filters and exports · Done (16 Dec 2026, FR-36)

**Stats** already includes 7, 30 and 90-day periods, charts, contractor performance, closure times, resident feedback and AI costs.

- [x] Add a custom date range, block, contractor, category, priority and status. Add a property selector in Phase 2.
- [x] Apply the same filters to totals, tables, charts and exports. Label whether each metric uses the report date or closure date.
- [x] Export all matching rows to CSV and download charts as PNG or PDF. Include the date range and selected filters. Keep personal details out of management summaries. *(Charts: PDF through Print / PDF; a separate PNG download is not built.)*

**Test** — Filter for December, Block A, Electrical and High. Check that the CSV includes results beyond page one and that its count matches the corresponding dashboard total.

**Result** — Passing: `backend/tests/test_stats_filters.py` (6 tests) and a browser check on 16 Dec 2026 (32 tickets on the page, 32 rows in the CSV). See [TESTING.md](TESTING.md).

## B. Properties and staff

### 3. Multi-property management · Done (17 Dec 2026, FR-44)

The current banner shows **Residensi**, two blocks and 200 units. Replace these fixed values with the selected property's details.

- [x] Let authorised managers add, edit, activate, deactivate and archive properties. Keep historical records when a property leaves management.
- [x] Support residential condominiums and serviced apartments. Configure blocks, units, house rules, facilities, contractor panels and billing arrangements per property.
- [x] Add a property switcher and a management overview. Enforce property access on every request, including search, exports, photos and Telegram updates.
- [x] Assign existing records to Residensi during migration. Check that ticket numbers, owners, photos and job histories still match.

**Example management structure**

```text
Management company
├── Residensi
│   ├── JMB manager and assigned staff
│   ├── Panel contractors
│   └── Residents and units
├── Eco Residence
│   └── Its own management team, contractors and residents
└── Genesis Residence
    └── Its own management team, contractors and residents
```

**Test** — Create the same unit number in two demo properties. A manager with access to both can switch between them. Staff assigned only to Residensi cannot open the other property's records, even with a direct link.

**Result** — Passing: `backend/tests/test_properties.py`. Notes: house rules and the contractor panel are still shared by all properties (one list each); an inactive property is labelled but not yet blocked from new tickets.

### 4. Staff management and escalation · Done (FR-37, FR-44)

Admins can already invite staff and contractor accounts. Staff can assign contractors, and HuniOne sends job updates and overdue reminders.

- [x] Add property-level roles for managers and staff. Allow managers to add, transfer, deactivate or remove staff access while keeping the audit history.
- [x] Assign an internal staff member to each complaint. Show who is responsible while a contractor is working.
- [x] Let staff escalate a case manually. Set rules for unassigned or overdue work and record the reason, recipient and time in the timeline.

**Test** — Leave a demo ticket unassigned past its configured deadline. Confirm the responsible manager receives one escalation and can assign it to a staff member. Remove that person's property access and verify the change.

**Result** — Passing: `backend/tests/test_office.py` and, for removing property access, `backend/tests/test_properties.py`. Managers (admins) give or remove staff access per property on the Properties page (audited).

## C. Finance and billing

### 5. Monthly maintenance fee collection · Done (16 Dec 2026, FR-40)

- [x] Generate a monthly invoice for each eligible unit. Track payments, receipts, partial payments, unpaid balances and overdue amounts (*tunggakan*).
- [x] Show a monthly dashboard with the amount billed, collected and outstanding. Add a chart showing paid, partially paid and unpaid units.
- [x] Export a collection report by property, block and month. Start with staff recording payments received. Online payment processing can be considered separately.

**Example for December 2026**

| Measure | Example |
| --- | ---: |
| Units billed | 200 |
| Monthly fee per unit | RM250 |
| Total billed | RM50,000 |
| Collected from 170 fully paid units | RM42,500 |
| Outstanding from 30 unpaid units | RM7,500 |
| Collection rate by amount | 85% |

**Test** — Record a payment of RM100 against one unpaid RM250 invoice. The unit should show **Partially paid**, its balance should be RM150 and the property balance should fall to RM7,400.

**Result** — Passing: `backend/tests/test_fees.py` (the exact example above).

### 6. Water bill management · Done for one property (16 Dec 2026, FR-43)

- [x] Configure whether the JMB manages water bills for each property. Give condominiums and serviced apartments separate settings where needed.
- [x] Record the unit, meter, previous and current readings, billing period and applicable rates. Flag unexpected readings for review.
- [x] Calculate consumption and charges in code. Let staff verify the draft bill before issuing it and retain a history of corrections.

**Test** — A meter reading rising from 120 to 135 m³ gives 15 m³ of consumption. Check the configured rate and verify a property with direct utility billing receives no JMB water invoice.

**Result** — Passing: `backend/tests/test_water.py` (15 m³ = RM 8.55 at the default rate; direct billing makes no bill).

### 7. Automated billing emails · Done for one property (16 Dec 2026, FR-41)

Reuse the existing email service. Billing reminders need their own schedule, balance checks and delivery history.

| Example schedule in Malaysia time | Action |
| --- | --- |
| 1st | Issue the month's invoices |
| 25th | Remind residents with outstanding balances |
| 28th | Apply the configured payment cutoff |
| 29th at 8 AM | Email the remaining unpaid or partially paid balances |
| Month-end | Send the collection summary to authorised management |

- [x] Configure the cutoff and reminder time per property. Handle short months by scheduling the follow-up for the day after the cutoff.
- [x] Recheck the balance before sending. Skip settled invoices, prevent duplicate reminders and record failed deliveries for retry.

**Test** — Use a test inbox. Settle one invoice before 8 AM and leave another partially paid. Run the reminder twice. Only the second account should receive one reminder for its remaining balance.

**Result** — Passing: `backend/tests/test_fees.py`. Settings are for the one property until item 3; the month-end summary email is not built (the CSV report covers it).

## D. Maintenance and facilities

### 8. Scheduled preventive maintenance · Done (16 Dec 2026, FR-39)

- [x] Register each facility or asset, its location, assigned contractor, checklist and next service date.
- [x] Create recurring jobs with reminders and due dates. Reuse **Accept job → Start work → Mark as done → Staff verification**.
- [x] Keep the service notes, completion photos, missed visits and next service date with the asset.

| Facility or task | Example interval | Example team |
| --- | --- | --- |
| Swimming pool maintenance | Weekly | Pool maintenance |
| Gym equipment inspection | Monthly | General maintenance |
| Lift servicing | Monthly | Lift contractor |
| Landscaping and tree care | Every two weeks | Landscaping |
| Common-area cleaning | Daily | Cleaning |
| Water tank maintenance | Set by management | Plumbing |

**Test** — Schedule a weekly pool job. Run the scheduler twice and confirm it creates one job for that date. Complete and verify the work, then check the service history and next visit.

**Result** — Passing: `backend/tests/test_maintenance.py`.

### 9. Facilities booking · Done for one property (16 Dec 2026, FR-42)

- [x] Let each property enable facilities such as the pool, gym, BBQ area, multipurpose hall, badminton court and meeting room.
- [x] Show availability, operating hours, capacity, maintenance closures and approval requirements.
- [x] Let residents request or cancel a booking through Telegram. Let staff approve or reject requests on the website. Send the outcome and booking reference to the resident.

**Test** — Two residents request the same exclusive hall slot. Only one booking can be confirmed. After cancellation, the slot becomes available again unless it is blocked for maintenance.

**Result** — Passing: `backend/tests/test_bookings.py` (residents use /book in Telegram; staff decide on the Bookings page).

## E. Residents and unit history

### 10. First-time resident registration · Done (FR-47, 17 Dec 2026)

Residents currently register in Telegram with a unit number and a one-time code. Website account invitations already use email verification.

- [x] Add resident invitations by email. Link each invitation to the correct property and unit, with an expiry time and one-time use.
- [x] Collect the resident's name, email, phone number, property, block, unit and owner or tenant status. Show registration status to authorised staff.
- [x] Link the verified profile to Telegram. Keep the current registration code option during rollout and provide a way to end access when occupants change.

**Proposed registration flow**

```text
Admin selects property and unit
    → Resident receives an email invitation
    → Resident verifies email and confirms profile details
    → Management confirms the unit relationship
    → Resident links Telegram and can submit complaints
```

**Test** — Complete a signup, try to reuse the link and check that it is rejected. Confirm a complaint from the linked Telegram account goes to the correct property and unit.

### 11. Unit and complaint history · Done for one property (16 Dec 2026, FR-38)

HuniOne already records a timeline on each ticket. A unit history would bring related tickets together for authorised staff.

- [x] Search by property, block and unit. Show previous complaints, repair notes, assigned companies, attachments, closure dates and reopened cases. *(By unit; the property choice comes with item 3.)*
- [x] Distinguish the reporting unit from the actual fault location. Flag repeated problems for staff review.
- [x] Keep previous occupants' personal details and private messages out of a new resident's view. *(The history is staff-only and shows no names or messages.)*

**Example history for a resident of unit A-01-03**

| Ticket | Report and location | Responsibility | Status |
| --- | --- | --- | --- |
| FF-000121 | Dripping tap inside the unit | Owner, subject to inspection if unclear | Closed |
| FF-000135 | Broken light in the shared corridor | Electrical contractor | Closed |
| FF-000156 | Block A lift malfunction | Lift contractor | In progress |

**Test** — Search for the unit and open all three records. The shared lift report should link to the main building ticket. A report of a burst pipe (*paip pecah*) should still trigger the existing emergency workflow, even when it comes from inside a unit.

## F. Telegram and AI

### 12. Multimedia complaints · Partial

| Input | Current behaviour | Proposed improvement |
| --- | --- | --- |
| Text | Stored and classified | Preserve the original message and current routing |
| Photo | JPEG or PNG stored for staff review | Support multiple photos and optional AI image analysis |
| Video | **Done in part (FR-52, 17 Dec 2026):** what is said in a video is written down and handled like text (the video is not kept) | Validate, compress and provide playback for authorised staff |
| Voice | **Done (FR-50, 17 Dec 2026):** transcribed (Malay and English), shown back to the resident, then handled like typed text | Transcribe Malay and English speech, show the text and allow corrections |

- [ ] Link each attachment to its ticket. Store media in protected file storage and keep the file reference, type, size and upload time in the database.
- [ ] Apply access checks, size limits and retention rules to every attachment. Mask personal data before sending text to the AI.
- [ ] Run the existing emergency checks on available text immediately. If media processing fails, keep the report available to staff and ask the resident for clarification.

**Example complaint flow**

```text
Resident sends text, a photo, a video or a voice note
    → HuniOne saves the report and links the evidence
    → Emergency checks and AI triage route the ticket
    → Staff review the case and assign a contractor if needed
    → Contractor records the work
    → Staff verify and close the ticket
    → Resident confirms the fix or reports that it is still unresolved
```

**Test** — Submit one case in each format using demo media. Check the correct ticket, transcript or attachment and staff access. Repeat with an unsupported file and a failed transcription. Verify that staff can follow up without losing the report.

## Proposed navigation

Show only the pages and properties available to the signed-in role. Keep the Ticket Board as the main staff workspace and build the new reports from the existing Stats page.

```text
HuniOne
├── Dashboard
├── Properties
├── Tickets
├── Residents
├── Contractors
├── Scheduled maintenance
├── Facilities booking
├── Renovations
├── Finance
│   ├── Maintenance fees
│   ├── Water bills
│   ├── Payment records
│   └── Outstanding balances
├── Reports and analytics
├── Staff and accounts
├── Notifications
├── Audit log
└── Settings
```

## Before completing each phase

- [ ] Run the relevant tests using fictional residents, demo accounts and a test inbox.
- [ ] Recheck Telegram submission, assignment, contractor completion, staff closure and resident feedback. Test reopening and cancelling unfinished jobs.
- [ ] Check the admin, staff and contractor views on desktop and mobile. Confirm each role can see only its permitted records.
- [ ] Record the test date, expected result, actual result and any remaining issues in [TESTING.md](TESTING.md).
- [ ] Update [REQUIREMENTS.md](REQUIREMENTS.md) and [WORKFLOWS.md](WORKFLOWS.md) as each proposal is adopted. Follow the existing [project guidelines](GUIDELINES.md) and document major decisions in [ARCHITECTURE.md](ARCHITECTURE.md).
