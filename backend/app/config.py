"""Settings read from environment variables (.env). Nothing secret is written in code."""

import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


def _required(name: str) -> str:
    value = os.getenv(name, "")
    if not value:
        raise RuntimeError(f"Missing setting {name}. Copy .env.example to .env and fill it in.")
    return value


@dataclass(frozen=True)
class Settings:
    database_url: str
    redis_url: str
    openai_api_key: str
    openai_model: str
    telegram_bot_token: str
    telegram_webhook_secret: str
    jwt_secret: str
    # Website login and the "verify your email" messages. The defaults suit a laptop; Docker sets SMTP_HOST.
    web_base_url: str = "http://localhost:3000"
    smtp_host: str = "127.0.0.1"
    smtp_port: int = 1025
    mail_from: str = "FixFlow AI <no-reply@fixflow.test>"
    # Real email (optional). Empty SMTP_USER = no login, which is right for Mailpit.
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_tls: bool = False               # STARTTLS: encrypt before logging in (Gmail: port 587)
    cookie_secure: bool = False          # set COOKIE_SECURE=true when the site runs on https
    session_hours: int = 8
    max_complaint_chars: int = 2000
    max_photo_bytes: int = 5 * 1024 * 1024
    messages_per_minute: int = 5


def load_settings() -> Settings:
    return Settings(
        database_url=_required("DATABASE_URL"),
        redis_url=_required("REDIS_URL"),
        openai_api_key=_required("OPENAI_API_KEY"),
        openai_model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
        telegram_bot_token=_required("TELEGRAM_BOT_TOKEN"),
        telegram_webhook_secret=_required("TELEGRAM_WEBHOOK_SECRET"),
        jwt_secret=_required("JWT_SECRET"),
        web_base_url=os.getenv("WEB_BASE_URL", "http://localhost:3000").rstrip("/"),
        smtp_host=os.getenv("SMTP_HOST", "127.0.0.1"),
        smtp_port=int(os.getenv("SMTP_PORT", "1025")),
        mail_from=os.getenv("MAIL_FROM", "FixFlow AI <no-reply@fixflow.test>"),
        smtp_user=os.getenv("SMTP_USER", ""),
        smtp_password=os.getenv("SMTP_PASSWORD", ""),
        smtp_tls=os.getenv("SMTP_TLS", "false").lower() == "true",
        cookie_secure=os.getenv("COOKIE_SECURE", "false").lower() == "true",
    )
