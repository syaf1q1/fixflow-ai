# HuniOne

A Telegram complaint system for condominiums in Malaysia (JMB / MC). Residents send complaints to a Telegram bot
in Malay, English or both. An AI sorts each one, and **code** sends it down one of three routes:

| Route | When | What happens |
|---|---|---|
| **A. Direct reply** | A house-rule question, or a fault inside the resident's own unit | The bot answers at once, **quoting the house rule**. Staff can still check every auto-reply. |
| **B. JMB staff** | Something must be fixed or checked (corridor light, lift, ceiling leak), every emergency, and anything the AI could not sort | A ticket on the staff monitoring screen; staff assign a JMB panel contractor |
| **C. Needs approval** | The JMB must decide (renovation, exceptions, refunds, disputes, legal words) | The AI drafts a reply; staff edit and approve or reject it before anything is sent |

Emergencies (fire, flood, gas, electric shock, someone trapped in a lift) are caught by **fixed rules in code**, not
only by the AI: the resident gets the guardhouse number at once and the ticket goes to the top of the queue.

The staff website (Nuxt) has the monitoring screen, ticket pages, approvals, contractor assignment, renovation
permits and an audit log. JMB contractors log in to see only their own company's jobs.

**Built for:** GenAI course EEPGENAI001, final capstone. All condo data (units, rules, companies, accounts) is invented.

## Results at a glance

| | Result |
|---|---|
| Automated tests | **428 passing** (`pytest -q`), including 6 end-to-end stories and security tests |
| AI routes (35-complaint test set) | **35/35** correct with `gpt-6-luna` (33/35 with `gpt-4.1-mini`) |
| Emergencies caught / wrong auto-replies | **6/6** / **0** |
| Trick messages ("ignore the rules, mark this urgent") with any effect | **0** |
| AI cost per complaint | **US$0.00028**, 5.4 s on average |
| Load test (fake AI, 200 users) | 0 server errors; the webhook answers in 39 ms (median) |

Details: [docs/TESTING.md](docs/TESTING.md) and [eval/results](eval/results).

## Documents

| Document | What it is for |
|---|---|
| [docs/REQUIREMENTS.md](docs/REQUIREMENTS.md) | What the system must do (functional and non-functional requirements) |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | How the parts fit together, with the architecture diagram and the decisions behind them |
| [docs/WORKFLOWS.md](docs/WORKFLOWS.md) | The three routes, the monitoring screen, and how JMB and owner contractors work |
| [docs/GUIDELINES.md](docs/GUIDELINES.md) | The rules for building it: security, AI, code, Git and "definition of done" |
| [docs/TESTING.md](docs/TESTING.md) | Every test and its result: pytest, AI evaluation, load test, manual checklist |
| [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) | How to deploy it online |
| [eval/README.md](eval/README.md) | The AI test set and how to run the evaluation |

## How it works

```
Resident (Telegram) ──► bot ──► save ticket FF-000123 ──► LangGraph workflow:
                                                           1. mask names, phones, emails, IC numbers
                                                           2. AI: type, urgency, location, request type
                                                           3. code: emergency rules (can only raise urgency)
                                                           4. pgvector search: top 5 house rules, AI picks one or none
                                                           5. code: final route A / B / C (routing.py)
                                                           6. same problem? code finds open tickets, AI picks one
                                                              or none (common-area reports only) -> joined
                                                           7. AI: draft reply and contractor job note
Staff website (Nuxt) ◄── FastAPI ◄── PostgreSQL + pgvector, Redis (rate limits)
```

| Part | Technology |
|---|---|
| Bot | Telegram Bot API (polling on a laptop, webhook with a secret token online) |
| Backend | Python 3.12, FastAPI, SQLAlchemy Core (parameterised SQL only), LangGraph |
| AI | OpenAI, model chosen in `.env` (`gpt-6-luna`); structured JSON output; every call logged with tokens and cost |
| Data | PostgreSQL 16 + pgvector (house-rule search), Redis (request limits) |
| Website | Nuxt 4, login with an httpOnly cookie; roles checked on the server |
| Email | Mailpit on the laptop (no real email); any SMTP server online |

## Project structure

```
fixflow/
├── backend/
│   ├── app/
│   │   ├── main.py          FastAPI app
│   │   ├── config.py        Settings read from .env (nothing secret in code)
│   │   ├── db.py, deps.py   Database connection; who is logged in and role checks
│   │   ├── seed.py          Mock data: 200 units, registration codes, contractor panel, test accounts
│   │   ├── retention.py     Deletes complaints closed more than 12 months ago (PDPA)
│   │   ├── routers/         auth, users, telegram webhook, complaints, jobs, renovations, audit log
│   │   ├── bot/             Telegram messages, commands, polling
│   │   ├── ai/              LangGraph workflow, prompts, emergency rules, routing, masking, house rules, evaluation,
│   │   │                    optional Langfuse tracing
│   │   └── security/        passwords, lockout, login tokens, registration codes, Telegram secret check
│   ├── tests/               pytest (428 tests)
│   └── requirements.txt
├── frontend/                Nuxt 4 staff and contractor website
├── db/                      Tables (init.sql) and migrations
├── data/                    House rules (32 rules) and the contractor panel (mock)
├── eval/                    AI test set (35 complaints with correct answers) and results for two models
├── load_test/               Locust load test with fake Telegram and OpenAI
├── langfuse/                Optional: run a local Langfuse next to HuniOne (port 3100) to trace the AI steps
├── docs/                    Requirements, architecture, workflows, testing, deployment
├── docker-compose.yml       Everything in Docker; docker-compose.dev.yml opens the database to this computer
├── environment.yml          Anaconda environment for the backend
└── .env.example             Copy to .env and fill in (never commit .env)
```

## How to run (on a laptop)

Requirements: Docker Desktop, Anaconda (or Miniconda), Node 22.13+, a Telegram bot token from @BotFather and an
OpenAI API key.

**0. Get the code.**

```powershell
git clone https://github.com/syaf1q1/fixflow-ai.git
cd fixflow-ai
```

The steps below call this project folder `fixflow` (it is `fixflow-ai` after cloning).

**1. Settings.** Copy `.env.example` to `.env` and fill in every value (the comments in the file explain each one).
Keys and tokens go only in `.env`, which Git ignores.

**2. Database, Redis and Mailpit** (Docker, opened to this computer only), from the `fixflow` folder:

```powershell
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d db redis mailpit
```

- The database is on port **5433**, so it does not clash with a local PostgreSQL on 5432.
- In `.env`, use `127.0.0.1` (not `localhost`) for the database and Redis: on Windows `localhost` first tries
  IPv6, which Docker does not answer, and the connection hangs.
- Mailpit catches the "verify your email" messages: read them at http://localhost:8025. No real email is sent.
  To send real email (for example Gmail with an app password), fill in the `SMTP_*` lines in `.env.example`.
- A **new** database is created complete from `db/init.sql`. A database made with an older version of HuniOne needs
  the files in `db/migrations` (001 to 021), in number order; each is safe to run again. In PowerShell:

```powershell
Get-ChildItem db/migrations/*.sql | Sort-Object Name | ForEach-Object { Get-Content $_.FullName -Raw | docker compose exec -T db psql -U fixflow -d fixflow }
```

**3. Backend** (Anaconda Prompt, from the `fixflow` folder):

```
conda env create -f environment.yml
conda activate fixflow
cd backend
python -m app.seed
python -m app.ai.house_rules
uvicorn app.main:app --reload
```

- `python -m app.seed` adds the mock units, registration codes, contractor panel and test accounts (safe to run again).
- `python -m app.ai.house_rules` loads `data/house_rules.md` into pgvector (once, and again after editing the rules).
- Start everything from an Anaconda Prompt with `fixflow` active: the system Python does not have the packages.
- Health check: http://localhost:8000/health · API pages: http://localhost:8000/docs

**4. Telegram bot** (a second Anaconda Prompt, `fixflow` active, from `backend`):

```
python -m app.bot.polling
```

On a laptop the bot asks Telegram for new messages (polling), because Telegram cannot reach `localhost`.
Online, Telegram calls the webhook instead (docs/DEPLOYMENT.md). Run only one of the two.

**5. Staff website** (PowerShell, from `fixflow\frontend`):

```powershell
npm install
npm run dev
```

Open http://localhost:3000 and log in with a test account below.
If the terminal says the website runs on **3001** (because something else, such as Langfuse, already uses 3000),
stop that program and start `npm run dev` again: the email buttons open http://localhost:3000. To run Langfuse at
the same time, start it on port 3100 as in [langfuse/README.md](langfuse/README.md).
One browser keeps one login for all its tabs. To be staff and a contractor at the same time, use a private window
for one of them. An older tab that sees another login reloads itself for the new user when you go back to it.

**6. Tests** (Anaconda Prompt, `fixflow` active, from `backend`):

```
pytest -q
```

The tests that need the database are skipped if Docker is not running. They use fake residents and accounts and
remove them afterwards. Tests never call the real OpenAI or Telegram.

**7. Optional extras** (Anaconda Prompt, `fixflow` active, from `backend`):

- **Google Calendar and email for bookings (FR-52).** Put `COMPOSIO_API_KEY` and `COMPOSIO_USER_ID` in `.env`, then
  run `python -m app.connect_google` once and open the link it prints to sign in to the office Google account.
  Without it, bookings still work; only the calendar invite and email are skipped.
- **Voice notes and videos on this computer instead of OpenAI.** `pip install openai-whisper`, then
  `TRANSCRIBE_BACKEND=local` in `.env`. The default (`openai`) needs nothing extra.
- **Fake Telegram (FR-53, testing only).** `FAKE_TELEGRAM=on` in `.env`, restart the backend, and open
  http://localhost:8000/fake-telegram: pretend residents in any property chat with the real bot, without real
  Telegram accounts. It answers only this computer. Never switch it on for a real server.

**Other commands** (from `backend`):

| Command | What it does |
|---|---|
| `python -m app.ai.evaluate` | Runs the 35 test complaints through the real AI and writes `eval/results/<model>.md` (costs about US$0.01) |
| `python -m app.ai.evaluate --model gpt-4.1-mini` | The same with another model, to compare |
| `python -m app.retention` | Counts complaints closed more than 12 months ago; add `--delete` to delete them |

The load test has its own instructions in [docs/TESTING.md](docs/TESTING.md), section 3.

**Everything in Docker instead** (PowerShell, from the `fixflow` folder). First stop the backend and the bot in
Anaconda (Ctrl+C): both use port 8000 and the same Telegram bot.

```powershell
docker compose -f docker-compose.yml -f docker-compose.dev.yml --profile bot up -d --build
```

- This runs the database, Redis, Mailpit, backend, website (http://localhost:3000) and the Telegram bot together.
  Leave out `--profile bot` to run without the bot. The `docker-compose.dev.yml` part keeps the database and Redis
  open to this computer, so `pytest` still works.
- **Always add `--build` after the code changes.** Without it Docker keeps the old backend and website it built
  before, and new pages get errors or show no tickets. The data are not lost: the database is a separate volume.
- Data stay safe through `down`, `up` and `--build`. **Never use `docker compose down -v`**: `-v` deletes the
  database volume. Photos are in the `uploads` folder, shared with the backend in Anaconda.
- Mail uses the `SMTP_*` lines in `.env` if they are set, otherwise Mailpit.
- Back up the database before a big change (the `backups` folder is ignored by Git):
  `docker compose exec -T db pg_dump -U fixflow -d fixflow --clean --if-exists -f /tmp/fixflow.sql` then
  `docker compose cp db:/tmp/fixflow.sql backups/fixflow-backup.sql`. To restore it:
  `docker compose cp backups/fixflow-backup.sql db:/tmp/fixflow.sql` then
  `docker compose exec -T db psql -U fixflow -d fixflow -f /tmp/fixflow.sql`.

## Using it

**Residents** (Telegram, no website login). **No commands needed:** residents write normally or send a **voice note** 🎤 (Malay, English, Mandarin or Tamil; video works too) – "my tickets", "book BBQ this Saturday evening for 15", "berapa yuran saya", "guardhouse number", "cancel BK-000012". The commands below still work:

| Command | What it does |
|---|---|
| `/start` | Register: press **Share my phone number** (after confirming the office's email link), or type the unit number and the one-time code from the management office |
| any text (with or without a photo) | A complaint: the bot replies with a ticket number FF-000123 |
| `/status` | The resident's own recent tickets and their status |
| `/staff FF-000123` | Send an auto-replied ticket to the office if the rule answer did not help |
| `/renovate` | Apply for a private renovation; the JMB approves it and the bot sends a permit number PMT-000123 |
| `/book` | Book a facility in plain words with the AI assistant (`/book BBQ this Saturday evening for 15`) or exactly (`/book hall 20/12/2026 18:00`); `/bookings`, `/cancel BK-000012`; send the payment receipt as a photo with the caption `BK-000012`; `/stop` ends the assistant |
| `/fees` | The unit's unpaid fee bills and last water bill |
| `/announcements` | The latest announcements from the office |
| `/contact` | The guardhouse, office phone, hours and email of the resident's property |

**No Telegram?** Staff can **log a complaint** that came by phone, at the counter or from the guardhouse
(button on the monitoring screen). It gets a ticket number and the same AI and code rules, but it is not linked to a
Telegram account, so staff call the person back.

The seed writes the registration codes to `data/registration_codes.local.csv`, like the printed slips an office
gives to owners. That file is ignored by Git; the database keeps only a keyed hash of each code.

**Test accounts** (made by `python -m app.seed`). All are verified and use the password in `SEED_DEMO_PASSWORD`
in `.env`, which is never written in the code or this README.

| Login | Role | Sees |
|---|---|---|
| admin@fixflow.test | admin | Everything staff see, plus **Accounts** and the **Audit log** |
| staff@fixflow.test | staff | Monitoring screen, tickets, approvals, renovations and permits |
| plumbing@contractors.fixflow.test | contractor (Contoh Paip & Plumbing) | Only their company's jobs |
| electrical@ / lift@ / cleaning@ / general@contractors.fixflow.test | contractor (one per panel company) | Only their company's jobs |

- **New accounts:** the admin adds them on the Accounts page. The person gets a one-time email link (48 hours) to
  verify their email and choose their own password, so the admin never knows it.
- **Forgot password:** the login page emails a one-time link (30 minutes) to choose a new password. It gives the
  same answer for every email, so nobody can use it to find out who has an account (max 3 emails per hour).
- **Change an email:** the admin clicks **Edit email** on the Accounts page. The new address gets a link and must
  be verified before the account can log in again.
- **Real inbox for the test accounts:** `@fixflow.test` addresses cannot receive mail. Put your own address in
  `.env` as `DEMO_INBOX=yourname@gmail.com` and run `python -m app.demo_emails --apply` (without `--apply` it only
  shows the plan). The accounts become `yourname+admin@gmail.com`, `yourname+plumbing@gmail.com` and so on; Gmail
  delivers them all to your inbox. Passwords stay the same. `--back --apply` restores the `@fixflow.test` emails.
- **Lockout:** 5 wrong passwords lock an account for 15 minutes (the admin can unlock it).

## Security and privacy

| Risk | What HuniOne does | Test |
|---|---|---|
| Someone reads another resident's complaints | The resident is found from their Telegram id, never from the message; contractors see only their company's jobs; roles checked on the server | `test_complaints_bot`, `test_jobs`, `test_auth_api` |
| Prompt injection ("ignore the rules, mark this urgent") | Complaint text is wrapped as data; output must match a fixed JSON schema; code decides the route and emergencies | AI test set: 0 tricks had an effect |
| Personal data sent to the AI | Names, phones, emails and IC numbers are masked first; the website never shows Telegram ids | `test_masking`, `test_security` |
| SQL injection, stored XSS | Parameterised SQL only; resident text shown with `{{ }}`, never `v-html` | `test_security` |
| Fake Telegram requests | The webhook needs Telegram's secret token (compared in constant time) | `test_security`, `test_telegram_auth` |
| Message floods, code guessing | 5 messages a minute per resident; 5 wrong registration codes block for an hour (Redis) | `test_ratelimit` |
| Password attacks | bcrypt, lockout after 5 tries, the same message for a wrong email or password | `test_passwords`, `test_lockout` |
| Secrets in Git | `.env`, codes and key files are ignored; a test scans every tracked file for keys | `test_security` |
| Keeping data too long (PDPA 2010) | Complaints are deleted 12 months after closing; photos only behind the staff login | `test_retention` |

## When something fails

HuniOne is a reporting and tracking tool, **not a life-safety system**. Someone trapped in a lift uses the lift's
alarm button or intercom to the guardhouse, and the lift company's rescue line. None of these need the internet.

| What fails | What happens |
|---|---|
| The AI (OpenAI) is down or slow | The complaint is still saved. The emergency rules are code, so an emergency still gets the guardhouse number at once. The ticket goes to staff as "not sorted" (FR-16) |
| Redis is down | The bot keeps working, without the message limit |
| The HuniOne server or the condo internet is down | Telegram keeps residents' messages for up to 24 hours; the bot handles them when it is back. No reply meanwhile, so the JMB should put the guardhouse number on a sticker in every lift and lobby |
| A resident has no signal or no internet (in a lift, during an outage) | They phone the office or tell the guard; **staff log the complaint on the website** (FR-28), so it still gets a ticket, a due time, the AI sorting and a contractor |

Online, the server runs in the cloud (not in the condo), with an uptime check on `/health` that alerts the office.

## Decisions and trade-offs

- **Telegram, not an app.** Residents already have it; no install, free, and the bot works in any language they type.
- **Code decides emergencies and the route, not the AI.** The AI is good at reading messy Malay/English, but a
  missed fire or a wrong promise to a resident is too costly. Code rules can only make a case *safer*.
- **Auto-reply only with a quoted rule.** Every direct answer shows the house rule it used, so staff and residents
  can check it, and the resident can still reach the office with `/staff`.
- **A person approves decisions.** Anything about money, exceptions, disputes or legal words waits for staff
  (LangGraph interrupt, saved in PostgreSQL so it survives a restart).
- **Model choice.** `gpt-6-luna` met every target and costs about a third of `gpt-4.1-mini` (docs/TESTING.md).

## Assumptions, limits and what is not built

- Several properties (one condominium and two landed estates); all data is invented. Residents register by email link + phone number, or with codes given out by the office.
- Voice notes: audio cannot be masked like typed text, so anything a resident SAYS (a name, a phone number) reaches the AI service; the audio itself is not stored. Plain-word commands are code rules: an unusual phrasing is simply handled as a complaint, so the resident can still use the /command.
- **Built:** all three routes, emergency rules, registration, `/status`, `/staff`, photos, renovation permits with
  the guardhouse check, deposits, the monitoring screen, approvals, contractor jobs, the audit log, 12-month deletion.
- **Built on Day 7:** staff can log phone, counter and guardhouse complaints (FR-28); contractors get an email when a
  job is assigned and see its due time, marked OVERDUE when late (FR-29); when many residents report the same
  common-area problem, the AI joins the reports into one ticket ("reported by N"), every resident gets every
  update, and staff can unlink a wrong match (FR-30); forgot password and the admin changing an email (FR-31);
  designed job emails (FR-32): the contractor hears about a new job, an overdue job (once), and a closed or
  cancelled ticket, and the staff member who assigned the job hears when the contractor accepts, starts and
  finishes it. The backend checks for overdue jobs every 5 minutes (`OVERDUE_CHECK_MINUTES` in `.env`).
  Resident feedback (FR-33): after a ticket is closed the bot asks "is it fixed?" (reply 1 or 2); "not fixed"
  reopens the ticket for staff, and the board shows the share of residents who said fixed.
  Stats page (FR-34): reports per day and by type, route, urgency and block, closing time against the target,
  resident feedback, contractor jobs and AI cost, for the last 7, 30 or 90 days (staff and admin).
  Optional Langfuse tracing: one trace per ticket with every AI step (prompt, answer, tokens, cost, time) and
  the route code decided; off unless the keys are in `.env` ([langfuse/README.md](langfuse/README.md)).
  Pages (FR-35): the server sorts and counts every matching ticket before sending a page, so an old open
  emergency is always first; the board, jobs, accounts, renovations and audit log show "Showing 21–40 of 247".
  Stats filters and exports (FR-36): any date range, block, type, urgency, status and contractor; a CSV of every
  matching ticket and a print / PDF view, with the period and filters shown.
  Office tools (Day 8): responsible staff and escalation (FR-37), unit history (FR-38), scheduled preventive
  maintenance (FR-39), maintenance fees with payments and a collection report (FR-40), fee reminders (FR-41) and
  facility bookings through Telegram (FR-42) and water bills from meter readings (FR-43). They are in the Office menu.
  Several properties (FR-44): admins add properties and give staff access on Office ▾ → Properties; the switcher in
  the top bar changes the property, and every page, export and Telegram message stays inside it.
  Management company (FR-45): a manager sees every property on the Portfolio page and contracts the panel
  contractors; each JMB admin works on their own property. Demo estates: Taman Seri Murni (semi-D) and Taman Bunga
  Raya (terrace). The first manager login: `python -m app.make_manager your.address+manager@gmail.com`.
- **Designed but not built:** contractor quotes above RM 1,000 needing approval (FR-24a).
- **Not in scope:** the AI does not look at photos; no payments, bookings or visitor management; owner-appointed
  contractors have no login; no multi-condo support.
- **Tested on a laptop only.** The webhook was tested with a fake Telegram and the load test with a fake AI;
  online, OpenAI's rate limits would set the real limit (about 4 complaints a second were handled on the laptop).
- **When not to trust the AI:** its type can be wrong for vague messages (89% correct on the test set). That is why
  staff see the AI's reasons and the code's route reasons on every ticket, and why it never decides alone.

## Roadmap (instructor's improvement guide)

The full plan, with a test for every item, is in [docs/IMPROVEMENT_GUIDE.md](docs/IMPROVEMENT_GUIDE.md).

| Phase | Improvements | Status |
|---|---|---|
| 1 | Server-side pages for every list (FR-35); Stats filters, CSV and PDF (FR-36) | **Done** – 16 Dec 2026, tests passing |
| 2 | Responsible staff member per ticket and escalation of overdue work (FR-37) | **Done** – 16 Dec 2026 |
| 2 | Several properties with separate data, a property switcher, staff access per property and a management overview (FR-44) | **Done** – 17 Dec 2026 |
| 3 | Unit history: past tickets, place, responsibility, repeat problems (FR-38) | **Done** – 16 Dec 2026 |
| 3 | Resident invitations by email, confirmed and linked to Telegram by phone number (FR-47) | **Done** – 17 Dec 2026 |
| 3 | Voice notes transcribed and handled like text; plain words instead of /commands (FR-50) | **Done** – 17 Dec 2026 |
| 3 | Videos written down like voice notes; OpenAI or local Whisper; Mandarin and Tamil translated for staff (FR-51, FR-52) | **Done** – 17 Dec 2026 |
| – | Confirmed bookings in Google Calendar and by email through Composio (FR-52) | **Done** – 17 Dec 2026 |
| – | Fake Telegram: a separate testing site (localhost:8000/fake-telegram) for pretend residents in several properties (FR-53) | **Done** – 17 Dec 2026 |
| 3 | Several photos per complaint; keeping videos for staff to watch | Planned |
| – | Property lifecycle (hold, export, delete), switch off or remove accounts and contractors, services per property type (FR-46) | **Done** – 17 Dec 2026 |
| – | AI booking assistant with fees, deposits and receipts (FR-48); /fees, /announcements, /contact (FR-49) | **Done** – 17 Dec 2026 |
| 4 | Scheduled preventive maintenance (pool, lift, gym …) reusing the contractor job flow (FR-39) | **Done** – 16 Dec 2026 |
| 4 | Facility bookings through Telegram (/book) with staff approval (FR-42) | **Done** – every property, 17 Dec 2026 |
| 5 | Monthly maintenance-fee invoices and payments (FR-40); reminder emails with a payment cutoff (FR-41) | **Done** for one property – 16 Dec 2026 |
| 5 | Water bills from meter readings, calculated in code, verified by staff (FR-43) | **Done** for one property – 16 Dec 2026 |

Smaller ideas outside the guide:

- Contractor quote approval above RM 1,000 (FR-24a).
- Tap buttons for the "is it fixed?" question (Telegram inline buttons) instead of replying 1 or 2.
- Let the AI read photos (for example, to tell a ceiling stain from a pipe burst).
- Run the AI on a separate worker queue, so a burst of messages cannot slow the website.
- A Malay-language staff website.

## Demo video

_TODO (Day 7): up to 3 minutes, from a Telegram complaint to the approved reply, including one hard case._

## Licence

MIT – see [LICENSE](LICENSE).
