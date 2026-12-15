# Architecture – FixFlow AI

![System architecture](architecture.png)

The diagram is drawn from [architecture.html](architecture.html) (open it in a browser to change it and take a new screenshot).

## Components

| Component | Technology | Job |
|---|---|---|
| Telegram bot | Telegram Bot API (polling on a laptop, webhook online) | Residents register, make complaints, check status, receive replies |
| Staff website | Nuxt 4 | Ticket monitoring screen, approvals, JMB contractor jobs, renovation permits |
| Backend | Python, FastAPI | API, webhook, permission checks, input checks, audit log |
| AI workflow | LangGraph, OpenAI Python SDK | Mask, sort, emergency rules, house-rules search, route (code), draft reply, wait for approval |
| Database | PostgreSQL + pgvector | Users, complaints, jobs, renovations, audit log, AI calls, house-rule embeddings, paused workflows |
| Cache | Redis | Message limit per resident, block after wrong registration codes |

## Complaint flow

1. Resident sends a complaint to the bot → online, Telegram calls `POST /telegram/webhook` (on a laptop,
   `python -m app.bot.polling` fetches the messages instead).
2. Backend checks the secret token, answers Telegram at once (the AI runs afterwards), finds the resident by Telegram ID, validates the text, saves the complaint.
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

### Decisions made during the build week

| Decision | Why | Trade-off |
|---|---|---|
| OpenAI Python SDK directly, not LangChain chat models | One small function (`call_structured`) logs every call's tokens, time and cost, and checks the JSON against a schema | LangChain is installed with LangGraph but not used for model calls |
| House rules: top 5 from pgvector, then the AI picks one or none, checked by code | The closest rule alone was right 13/18 times; with the AI picking from 5 it was 17/18 | One extra AI call for rule questions |
| Own-unit faults may only be auto-answered with Rule 7.1 (code) | The AI test set found a wrong auto-reply (a vague message answered with the ceiling-leak rule) | Some own-unit questions go to staff |
| Paused approval workflows saved in PostgreSQL (LangGraph checkpointer) | An approval survives a backend restart | More tables in the database |
| The webhook answers Telegram at once; the AI runs afterwards | The load test showed the webhook waiting 5 s; Telegram resends slow updates, which would save a complaint twice | If the backend stops in the middle, that one AI answer is lost; the ticket is already saved, so staff still see it |
| Polling on the laptop, webhook online | Telegram cannot reach `localhost`; no tunnel needed for development | Two ways in, tested separately (webhook with a fake Telegram) |
| Photos sent as the raw request body; type read from the first bytes; random file names | No extra upload library; a file named `.jpg` cannot hide a script | Only JPEG and PNG |
| If Redis is down, the bot keeps working without limits | Residents can still report an emergency | No flood protection until Redis is back |
| Code checks renovation dates and workers; the AI only summarises | Rules 1.x are exact, so code is safer and cheaper than AI | The AI summary is a help for staff, never the decision |
| Docker: photos in the `uploads` folder, `data` and `eval` mounted; the backend runs as a normal user; ports on 127.0.0.1 only | Photos survive a rebuild and are the same whether the backend runs in Docker or in Anaconda; the house rules and seed work inside Docker | Found on Day 7: photo uploads and the seed failed in the all-Docker setup; on 15 Dec a backend image left from 12 Dec answered "not built yet", so the new website showed no tickets. Fix: always `up --build` |
| Staff-logged complaints (phone, counter, guardhouse) are not linked to any Telegram account | A caller's identity is not checked, so linking the ticket to the unit's registered resident could send their details to the wrong person | Staff call the person back; the bot sends nothing about these tickets |
| The new-job email has the ticket, type, urgency, place and due time, but not the job note or the resident's words | Email leaves FixFlow and can be forwarded; the details stay behind the contractor login | The contractor must log in to read the job note |
| Same problem: code finds up to 5 open tickets (same type, common area, 48 hours), the AI only picks one or none | Same pattern as the house-rules search: code limits what the AI can choose, so it can join tickets but never invent one, and it sees AI-written job notes, not other residents' words | One extra small AI call when there are candidates; a person can unlink a wrong match |
| AI cost rows kept when old complaints are deleted, but unlinked | The cost report still adds up; they hold no resident text | – |

## Future improvements

- Contractor quotes above RM 1,000 need approval before work starts (FR-24a, designed but not built).
- Reminders to staff when a ticket becomes overdue (Telegram or email).
- Let the AI look at photos, for example to tell a ceiling stain from a burst pipe.
- Run the AI on a separate worker queue, so a burst of messages cannot slow the website.
- Several condos with separate data; a WhatsApp channel; a Malay-language staff website.
- Contractor view tuned for phones (the website works on a phone but is built for a desk).
