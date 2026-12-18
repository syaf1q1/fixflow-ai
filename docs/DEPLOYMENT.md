# Deployment – HuniOne

HuniOne was built and tested on a laptop. These are the steps to run it online on one Linux server with Docker.
To run it on a laptop, see the README.

## 1. Requirements
- Docker and Docker Compose
- A Telegram bot token from @BotFather
- An OpenAI API key
- A server with a domain name and HTTPS in front of the backend and website (for example Caddy or Nginx), because
  Telegram only calls `https://` webhooks and the login cookie needs HTTPS

## 2. Steps
1. `cp .env.example .env` and fill in every value. For online use also set:
   - `COOKIE_SECURE=true` (the login cookie is then only sent over HTTPS)
   - `WEB_BASE_URL=https://<your website address>` (used for CORS and the email links)
   - new long random values for `JWT_SECRET`, `TELEGRAM_WEBHOOK_SECRET` and `POSTGRES_PASSWORD` (not the laptop ones)
   - real email: the `SMTP_*` lines
   - `FAKE_TELEGRAM=off` (the Fake Telegram testing site must never run on a real server)
   - in `docker-compose.yml`, `NUXT_PUBLIC_API_BASE` must be the public HTTPS address of the backend
2. `mkdir -p uploads && sudo chown 1000 uploads` (photos are kept in this folder; the backend runs as user 1000),
   then `docker compose up -d --build`. Use `--build` again after every code update, or the old code keeps running.
   The backend (8000) and website (3000) listen on 127.0.0.1 only: the HTTPS server on the same machine
   (Caddy or Nginx) forwards to them. Never run `docker compose down -v`: it deletes the database volume.
3. Set the Telegram webhook (replace the values):
   ```powershell
   curl.exe -X POST "https://api.telegram.org/bot<BOT_TOKEN>/setWebhook" -d "url=<PUBLIC_URL>/telegram/webhook" -d "secret_token=<TELEGRAM_WEBHOOK_SECRET>"
   ```
4. Add the mock data and load the house rules into pgvector:
   ```
   docker compose exec backend python -m app.seed
   docker compose exec backend python -m app.ai.house_rules
   ```
5. Open the staff website and log in with the admin account. For real use, add the real staff through the
   **Accounts** page and remove the test accounts; do not run the seed's test accounts on a live system.
6. Do not run `python -m app.bot.polling` on the server, and do not start the `bot` profile there: polling removes
   the webhook.

## 3. Production notes
- Only the backend's HTTPS port is public; PostgreSQL and Redis are on the internal Docker network only.
- Back up the database daily, and encrypt the backups, for example:
  `docker compose exec -T db pg_dump -U fixflow fixflow | gzip > fixflow-$(date +%F).sql.gz`, then encrypt and copy it off the server.
- Back up the `uploads` folder (residents' and contractors' photos) too; photos are only served behind the staff login.
- The bot token, OpenAI key and passwords live only in `.env` on the server. If one leaks, create a new one
  (@BotFather `/revoke`, a new OpenAI key) and restart the backend.
- Delete closed complaints after 12 months (NFR-09, PDPA 2010): run once a day, for example with cron at 3 am:
  ```
  0 3 * * * cd /opt/fixflow && docker compose exec -T backend python -m app.retention --delete
  ```
  `python -m app.retention` without `--delete` only counts. Open tickets are never deleted. AI cost rows and
  the audit log are kept (no resident text); the audit log gets a `retention_delete` row with the number deleted.
  `RETENTION_MONTHS` in `.env` changes the 12 months, if the JMB's policy is different.
