# Deployment – FixFlow AI

_Filled in on Day 7. Outline:_

## 1. Requirements
- Docker and Docker Compose
- A Telegram bot token from @BotFather
- An OpenAI API key
- A public HTTPS address for the Telegram webhook (for development: a tunnel such as ngrok or Cloudflare Tunnel)

## 2. Steps
1. `copy .env.example .env` and fill in every value.
2. `docker compose up -d --build`
3. Set the Telegram webhook (replace the values):
   ```powershell
   curl.exe -X POST "https://api.telegram.org/bot<BOT_TOKEN>/setWebhook" -d "url=<PUBLIC_URL>/telegram/webhook" -d "secret_token=<TELEGRAM_WEBHOOK_SECRET>"
   ```
4. Add the mock data and load the house rules into pgvector:
   ```
   docker compose exec backend python -m app.seed
   docker compose exec backend python -m app.ai.house_rules
   ```
5. Open the staff website and log in with the admin account.

## 3. Production notes
- Only the backend's HTTPS port is public; PostgreSQL and Redis are on the internal Docker network only.
- Back up the database daily, and encrypt the backups.
- Delete closed complaints after 12 months (NFR-09, PDPA 2010): run once a day, for example with cron at 3 am:
  ```
  0 3 * * * cd /opt/fixflow && docker compose exec -T backend python -m app.retention --delete
  ```
  `python -m app.retention` without `--delete` only counts. Open tickets are never deleted. AI cost rows and
  the audit log are kept (no resident text); the audit log gets a `retention_delete` row with the number deleted.
  `RETENTION_MONTHS` in `.env` changes the 12 months, if the JMB's policy is different.
