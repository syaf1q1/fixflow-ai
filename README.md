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
│   │   ├── routers/         auth, telegram webhook, complaints, jobs
│   │   ├── bot/             Telegram Bot API calls and message handling
│   │   ├── ai/              LangGraph workflow, emergency rules, data masking, prompts
│   │   └── security/        passwords, Telegram secret check
│   ├── tests/               pytest tests
│   └── requirements.txt
├── frontend/                Nuxt 4 staff and contractor website
├── db/init.sql              Database tables (PostgreSQL + pgvector)
├── data/                    Mock condo data: house rules, sample units
├── eval/                    AI test set (30+ sample complaints with correct answers)
├── load_test/               Locust load test
├── docker-compose.yml
└── .env.example             Copy to .env and fill in (never commit .env)
```

## How to run (development)

Requirements: Docker Desktop, Anaconda (or Miniconda), Node 22.13+.

**1. Settings.** Copy `.env.example` to `.env` and fill in every value (see the comments in the file).

**2. Database and Redis** (in Docker, opened to this computer only):

```powershell
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d db redis
```

The database is on port **5433** on your computer, so it does not clash with a local PostgreSQL on 5432.

**3. Backend** (Anaconda Prompt):

```
conda env create -f environment.yml
conda activate fixflow
cd backend
uvicorn app.main:app --reload
```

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

_TODO (Day 1): list the seeded staff, contractor and resident test accounts._

## Assumptions, risks and limits

_TODO (Day 7): assumptions, risks, what is built vs only designed, when not to trust the AI, improvement plan._

## Demo video

_TODO (Day 7): up to 3 minutes, from a Telegram complaint to the approved reply, including one hard case._

## Licence

MIT – see [LICENSE](LICENSE).
