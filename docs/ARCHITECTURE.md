# Architecture – FixFlow AI

![System architecture](architecture.png)

## Components

| Component | Technology | Job |
|---|---|---|
| Telegram bot | Telegram Bot API (webhook) | Residents register, make complaints, check status, receive replies |
| Staff website | Nuxt 4 | Ticket monitoring screen, approvals, JMB contractor jobs, renovation permits |
| Backend | Python, FastAPI | API, webhook, permission checks, input checks, audit log |
| AI workflow | LangGraph, LangChain, OpenAI API | Sort, emergency rules, house-rules search, route (code), draft reply, wait for approval |
| Database | PostgreSQL + pgvector | Users, complaints, jobs, audit log, house-rule chunks with embeddings |
| Cache | Redis | Request limits per resident |

## Complaint flow

1. Resident sends a complaint to the bot → Telegram calls `POST /telegram/webhook`.
2. Backend checks the secret token, finds the resident by Telegram ID, validates the text, saves the complaint.
3. LangGraph workflow: mask personal data → AI sorts type, urgency, location and request type → emergency rules →
   (house-rules search) → **code picks the route** → draft reply and job note.
4. One of three routes (details in [WORKFLOWS.md](WORKFLOWS.md)):
   - **Direct reply:** the bot answers at once, quoting the house rule.
   - **JMB staff:** the bot sends a fixed "received" message; the ticket appears on the monitoring screen;
     staff assign a JMB-appointed contractor for common-area work.
   - **Needs approval:** the workflow pauses; staff edit and approve or reject; then the bot sends the reply.
5. Private renovation (`/renovate`): code checks the dates, the AI summarises, staff approve, the bot sends a permit.
   The owner's own contractor gets no login.

## Decisions and trade-offs

| Decision | Why | Trade-off |
|---|---|---|
| Telegram bot for residents | Residents already have Telegram; no app to install; trainer's instruction | Bot chats are not end-to-end encrypted, so residents describe the problem only and personal details stay in the database |
| Bot API called directly with `httpx` (not `python-telegram-bot`) | The webhook is a normal FastAPI route; fewer dependencies and version conflicts | We write a few small helper functions ourselves |
| Emergency rules in code | An emergency must never be missed, even if the AI is wrong | Rules need keyword lists in Malay and English, kept up to date |
| Three routes; code makes the final choice | Simple rule questions get an instant answer; risky cases always reach a person | Some easy cases go to staff because a check failed (safe, but more work for staff) |
| Auto-reply only with a quoted house rule | The bot never makes up policy; the resident can see where the answer comes from | Questions not in the rules wait for staff |
| Approval for permission, money and legal matters | These are JMB decisions, not AI decisions | Slower replies for these cases |
| JMB contractors log in; owner contractors do not | The JMB manages and pays its own panel; it only gives permits to owner contractors | The guardhouse checks permits by number, not by contractor account |
| Due times by urgency, shown as overdue | Staff see at a glance what is late | Targets are mock values for the demo |
| AI does not read photos | Keeps the one-week scope realistic | Staff must look at photos themselves |
| Parameterised SQL with SQLAlchemy Core | Clear SQL (as learned in the database module) and safe from SQL injection | More SQL to write than an ORM |
| Website login in an httpOnly, SameSite=Strict cookie (JWT inside) | Page scripts cannot read it (XSS cannot steal it) and other sites cannot use it (CSRF) | Website and API must use the same host name (`localhost`) |
| Admin invites; the user sets their own password through the email link | The admin never knows a password; the email is proven at the same time | Needs a mail server (Mailpit in development) |
| Same "wrong email or password" message and timing for unknown emails | An attacker cannot find out which emails have accounts | A user who mistypes their email gets a less specific message |
| Registration codes stored as a keyed hash (HMAC), not bcrypt | 200 codes hash in milliseconds; without the server key the hashes are useless | Changing `JWT_SECRET` makes the unused codes invalid (run the seed again) |

_TODO (Day 7): add any new decisions made during the build week._

## Future improvements

_TODO (Day 7): for example AI photo analysis, several condos, WhatsApp channel, contractor mobile view._
