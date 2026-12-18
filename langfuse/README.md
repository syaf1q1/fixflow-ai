# AI tracing with Langfuse (optional)

HuniOne already logs every AI call in its own database (`ai_runs`: step, tokens, time, cost; shown on the Stats
page). Langfuse adds a **picture of each complaint's AI workflow**: one trace per ticket, with every step in order.

| In Langfuse | What it shows |
|---|---|
| Trace `FF-000123` (session = the ticket) | One complaint. Its **output is what code decided**: type, urgency, emergency rules, the AI's suggested route, the final route and the route reasons |
| `classify`, `pick_rule`, `same_problem`, `draft` | Each AI call: the prompt (masked complaint text), the JSON answer, tokens, cost, time; failed calls in red with the reason |
| `embed` | The house-rule search (embedding) call |
| `Renovation 8`, `Eval case 12` | Renovation summaries and the evaluation runs (`python -m app.ai.evaluate`) |

Privacy: Langfuse gets the same **masked** text OpenAI gets (phone, IC and email numbers are replaced before the AI
step). No Telegram ids or resident names are added. Tracing is **off** unless both keys are in `.env`, and a
Langfuse error never changes what happens to a complaint.

## Run Langfuse next to HuniOne

Langfuse's own `docker-compose.yml` uses port **3000** (HuniOne's website) and **6379** (HuniOne's Redis).
`docker-compose.ports.yml` in this folder moves the Langfuse website to **3100** and keeps its Redis off the
host. It does not change any Langfuse file, and the data stays (same project name `langfuse`).

1. Stop Langfuse if it runs (PowerShell, from your Langfuse folder): `docker compose -p langfuse stop`
2. Start it with the extra file (PowerShell, from the `fixflow` folder; use your own Langfuse folder):
   ```
   docker compose -p langfuse -f C:\path\to\langfuse\docker-compose.yml -f langfuse\docker-compose.ports.yml up -d
   ```
3. Open http://localhost:3100, log in, open (or create) a project, then **Settings → API keys → Create**.
4. Put the keys in HuniOne's `.env` (never in Git, never on a slide):
   ```
   LANGFUSE_PUBLIC_KEY=pk-lf-...
   LANGFUSE_SECRET_KEY=sk-lf-...
   LANGFUSE_BASE_URL=http://localhost:3100
   ```
5. `pip install -r requirements.txt` (adds the `langfuse` package), then restart the backend and the bot.
6. Send a complaint to the bot. Its trace appears in Langfuse → **Tracing** within a few seconds.

To turn tracing off, empty the two keys and restart. If Docker Desktop starts Langfuse by itself with the old
ports (3000), stop it and start it again with step 2.
