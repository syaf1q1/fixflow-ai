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


def send_password_reset_email(to: str, link: str) -> None:
    """Forgot password (FR-31). Sent only to the account's own email, never shown on the website."""
    send_email(
        to,
        "FixFlow AI: reset your password",
        "Hello,\n\n"
        "Someone asked to reset the password of your FixFlow AI account.\n"
        "Open this link to choose a new password (it works once, for 30 minutes):\n\n"
        f"{link}\n\n"
        "If you did not ask for this, ignore this email: your password stays the same.\n\n"
        "FixFlow AI - Residensi Contoh management office (demo project, mock data)\n",
    )


# Reserved names (RFC 2606 / 6761) that can never receive mail. The demo logins use them (e.g. @fixflow.test).
RESERVED_DOMAINS = (".test", ".example", ".invalid", ".localhost")


def can_deliver(address: str) -> bool:
    """Mailpit (no SMTP login) catches every address. A real mail server cannot deliver to a reserved test domain,
    so sending there would only bounce back into the sender's mailbox."""
    if not load_settings().smtp_user:
        return True
    return not address.lower().rstrip(".").endswith(RESERVED_DOMAINS)


def send_new_job_email(to: str, ticket: str, job_type: str, urgency: str, where: str, due: str) -> None:
    """Tells a JMB contractor that the office assigned their company a job (FR-24).

    Only what is needed to plan the visit: no resident name, phone, Telegram id or message, and no job note
    (email leaves FixFlow, so the details stay behind the contractor login).
    """
    send_email(
        to,
        f"FixFlow AI: new job {ticket} ({urgency})",
        "Hello,\n\n"
        "The JMB management office has assigned your company a new job.\n\n"
        f"Job:      {ticket}\n"
        f"Type:     {job_type}\n"
        f"Urgency:  {urgency}\n"
        f"Where:    {where}\n"
        f"Due by:   {due}\n\n"
        f"Log in to see the job note and update it: {load_settings().web_base_url}/jobs\n"
        "For an emergency the office will also phone you.\n\n"
        "FixFlow AI - Residensi Contoh management office (demo project, mock data)\n",
    )
