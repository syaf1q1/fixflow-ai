# FixFlow AI

A Telegram complaint system for condominiums in Malaysia. Residents make complaints to a Telegram bot; an AI
sorts each complaint by type and urgency, answers house-rule questions with the rule it used, and drafts a reply.
Management staff approve every reply on a website before the bot sends it.

> **Status:** project skeleton. The build runs 14–20 Dec 2026 (see `../FixFlow_Build_Plan.md`).
> Sections marked _TODO_ are filled in during the build week.

## Documents

| Document | What it is for |
|---|---|
| [docs/REQUIREMENTS.md](docs/REQUIREMENTS.md) | What the system must do (functional and non-functional requirements) |
| [docs/GUIDELINES.md](docs/GUIDELINES.md) | The rules for building it: security, AI, code, Git and "definition of done" |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | How the parts fit together, and the decisions behind them |
| [docs/WORKFLOWS.md](docs/WORKFLOWS.md) | The three AI routes, the staff monitoring screen, and how JMB and owner contractors work |
| [docs/TESTING.md](docs/TESTING.md) | Test plan and results (filled in on Day 5–6) |
| [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) | How to deploy and run it (filled in on Day 7) |

## Project structure

```
fixflow-ai/
├── backend/                 Python + FastAPI (API, Telegram webhook, AI workflow)
│   ├── app/
│   │   ├── main.py          FastAPI app and routes
│   │   ├── config.py        Settings read from .env
│   │   ├── db.py            Database connection (parameterised SQL only)
│   │   ├── deps.py          Who is logged in, and role checks for every website route
│   │   ├── seed.py          Mock data: 200 units, registration codes, contractor panel, test accounts
│   │   ├── routers/         auth, users (admin), telegram webhook, complaints, jobs, renovations
│   │   ├── bot/             Telegram Bot API calls and message handling
│   │   ├── ai/              LangGraph workflow, emergency rules, data masking, prompts
│   │   └── security/        passwords, lockout, login tokens, registration codes, Telegram secret check
│   ├── tests/               pytest tests
│   └── requirements.txt
├── frontend/                Nuxt 4 staff and contractor website
├── db/init.sql              Database tables (PostgreSQL + pgvector); db/migrations/ for existing databases
├── data/                    Mock condo data: house rules, sample units
├── eval/                    AI test set (30+ sample complaints with correct answers)
├── load_test/               Locust load test
├── docker-compose.yml
└── .env.example             Copy to .env and fill in (never commit .env)
```

## How to run (development)

Requirements: Docker Desktop, Anaconda (or Miniconda), Node 22.13+.

**1. Settings.** Copy `.env.example` to `.env` and fill in every value (see the comments in the file).

**2. Database, Redis and Mailpit** (in Docker, opened to this computer only):

```powershell
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d db redis mailpit
```

- The database is on port **5433** on your computer, so it does not clash with a local PostgreSQL on 5432.
- In `.env`, use `127.0.0.1` (not `localhost`) for the database and Redis: on Windows `localhost` first tries
  IPv6, which Docker does not answer, and the connection hangs.
- Mailpit catches the "verify your email" messages: read them at http://localhost:8025. No real email is sent.
  To send real email instead (e.g. Gmail with an app password), fill in the `SMTP_*` lines shown in
  `.env.example` and restart the backend. The mailer refuses to log in without TLS.
- A database created before Day 1 needs the new table once:
  `docker compose exec -T db psql -U fixflow -d fixflow < db/migrations/001_day1_login.sql`

**3. Backend** (Anaconda Prompt):

```
conda env create -f environment.yml
conda activate fixflow
cd backend
python -m app.seed
uvicorn app.main:app --reload
```

`python -m app.seed` adds the mock data (safe to run again). Start `uvicorn` from this Anaconda Prompt with
`fixflow` active, not from a plain terminal: the system Python does not have the project's packages.

- Health check: http://localhost:8000/health
- API pages: http://localhost:8000/docs

**4. Staff website** (another terminal):

```powershell
cd frontend
npm install
npm run dev
```

- Staff website: http://localhost:3000

**5. Tests** (Anaconda Prompt, environment active):

```
cd backend
pytest -q
```

**Everything in Docker instead:** `docker compose up --build` runs the database, Redis, backend and website
together (the backend then reaches the database inside Docker, so no ports are opened for it).

## Test accounts

Made by `python -m app.seed`. All website accounts are already verified and use the password you put in
`SEED_DEMO_PASSWORD` in `.env` (never written in the code or this README).

| Login | Role | Sees |
|---|---|---|
| admin@fixflow.test | admin | Tickets, renovations, **Accounts** (add accounts, resend links, unlock) |
| staff@fixflow.test | staff | Tickets and renovations |
| plumbing@contractors.fixflow.test | contractor (Contoh Paip & Plumbing) | Only their company's jobs |
| electrical@ / lift@ / cleaning@ / general@contractors.fixflow.test | contractor (one per panel company) | Only their company's jobs |

- **New accounts:** the admin adds them on the Accounts page. The person gets an email link (in Mailpit) to verify
  the email and choose their own password, so the admin never knows it. The link works once, for 48 hours.
- **Lockout:** 5 wrong passwords lock the account for 15 minutes (the admin can unlock it).
- **Residents** have no website login. They register in Telegram with `/start`, their unit number and a one-time
  code. The seed writes the codes to `data/registration_codes.local.csv`, like the printed slips the office gives
  to owners. That file is ignored by Git; only a keyed hash of each code is in the database.
- All units, companies and accounts are invented (mock data).

## Assumptions, risks and limits

_TODO (Day 7): assumptions, risks, what is built vs only designed, when not to trust the AI, improvement plan._

## Demo video

_TODO (Day 7): up to 3 minutes, from a Telegram complaint to the approved reply, including one hard case._

## Licence

MIT – see [LICENSE](LICENSE).
