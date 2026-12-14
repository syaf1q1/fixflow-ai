"""Sends email through SMTP.

- Development (default): Mailpit at 127.0.0.1:1025, no login. Read the mail at http://localhost:8025.
- Real email (optional): set SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD and SMTP_TLS=true in .env,
  e.g. Gmail: smtp.gmail.com, 587, your Gmail address and a Google *app password* (not your normal password).
"""

import smtplib
import ssl
from email.message import EmailMessage

from app.config import load_settings


class MailSettingsError(RuntimeError):
    """The .env mail settings are unsafe or incomplete."""


def send_email(to: str, subject: str, body: str) -> None:
    settings = load_settings()
    if settings.smtp_user and not settings.smtp_tls:
        # Never send the mail password without encryption.
        raise MailSettingsError("SMTP_USER is set, so SMTP_TLS must be true.")
    if settings.smtp_user and not settings.smtp_password:
        raise MailSettingsError("SMTP_USER is set but SMTP_PASSWORD is empty.")

    message = EmailMessage()  # refuses line breaks in headers, so user input cannot add headers
    message["From"] = settings.mail_from
    message["To"] = to
    message["Subject"] = subject
    message.set_content(body)

    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as smtp:
        if settings.smtp_tls:
            smtp.starttls(context=ssl.create_default_context())  # checks the server's certificate
        if settings.smtp_user:
            smtp.login(settings.smtp_user, settings.smtp_password)
        smtp.send_message(message)


def send_verification_email(to: str, link: str) -> None:
    send_email(
        to,
        "FixFlow AI: verify your email and set your password",
        "Hello,\n\n"
        "An account was created for you on the FixFlow AI staff website.\n"
        "Open this link to verify your email and choose your password (it works once, for 48 hours):\n\n"
        f"{link}\n\n"
        "If you did not expect this email, you can ignore it.\n\n"
        "FixFlow AI - Residensi Contoh management office (demo project, mock data)\n",
    )
