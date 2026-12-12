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
4. Load the house rules into the database: _TODO (script name)_.
5. Open the staff website and log in with the admin account.

## 3. Production notes
- Only the backend's HTTPS port is public; PostgreSQL and Redis are on the internal Docker network only.
- Back up the database daily, and encrypt the backups.
- Delete closed complaints after 12 months (scheduled job): _TODO_.
