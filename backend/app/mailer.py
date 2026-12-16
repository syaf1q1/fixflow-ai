"""Sends email through SMTP, as plain text plus a designed HTML version (FR-29, FR-32).

- Development (default): Mailpit at 127.0.0.1:1025, no login. Read the mail at http://localhost:8025.
- Real email (optional): set SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD and SMTP_TLS=true in .env,
  e.g. Gmail: smtp.gmail.com, 587, your Gmail address and a Google *app password* (not your normal password).

Every email is built by layout(): a blue FixFlow header, a short message, a table of details and one button.
All values are HTML-escaped, and the HTML uses inline styles and tables only, because mail apps (Gmail, Outlook)
remove <style> blocks and scripts. No images, so nothing is loaded from the internet when the email is opened.
"""

import smtplib
import ssl
from email.message import EmailMessage
from html import escape

from app.config import load_settings

FOOTER = "FixFlow AI - Residensi Contoh management office (demo project, mock data)"
BLUE, INK, MUTED, LINE = "#0749ed", "#0f172a", "#64748b", "#e2e8f0"
# Coloured label for an urgency or a job step, so the important word stands out.
TONES = {"emergency": "#dc2626", "high": "#ea580c", "normal": "#0749ed", "low": "#16a34a",
         "overdue": "#dc2626", "cancelled": "#64748b", "done": "#16a34a", "closed": "#16a34a"}


class MailSettingsError(RuntimeError):
    """The .env mail settings are unsafe or incomplete."""


def send_email(to: str, subject: str, body: str, html: str | None = None) -> None:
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
    if html:
        message.add_alternative(html, subtype="html")  # mail apps show this; old ones show the text above

    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as smtp:
        if settings.smtp_tls:
            smtp.starttls(context=ssl.create_default_context())  # checks the server's certificate
        if settings.smtp_user:
            smtp.login(settings.smtp_user, settings.smtp_password)
        smtp.send_message(message)


def layout(title: str, lines: list[str], rows: list[tuple[str, str]] = (), button: tuple[str, str] | None = None,
           tone: str | None = None, after: list[str] = ()) -> tuple[str, str]:
    """Returns (plain text, HTML) for one email.

    title: the heading. lines: short paragraphs before the details. rows: (label, value) pairs.
    button: (text, link). tone: a TONES key that adds a coloured label next to the heading. after: closing lines.
    """
    width = max((len(label) for label, _ in rows), default=0) + 2
    text = ["Hello,", "", *lines]
    if rows:
        text += [""] + [f"{label + ':':<{width}}{value}" for label, value in rows]
    if button:
        text += ["", f"{button[0]}: {button[1]}"]
    if after:
        text += ["", *after]
    text += ["", FOOTER, ""]

    label = ""
    if tone in TONES:
        label = (f'<span style="display:inline-block;margin-left:8px;padding:2px 10px;border-radius:999px;'
                 f'background:{TONES[tone]};color:#ffffff;font-size:12px;font-weight:700;vertical-align:middle;'
                 f'text-transform:uppercase;letter-spacing:.04em">{escape(tone)}</span>')
    paragraphs = "".join(f'<p style="margin:0 0 12px;color:{INK};font-size:15px;line-height:1.5">{escape(line)}</p>'
                         for line in lines)
    table = ""
    if rows:
        cells = "".join(
            f'<tr><td style="padding:9px 12px;border-top:1px solid {LINE};color:{MUTED};font-size:13px;'
            f'white-space:nowrap;vertical-align:top">{escape(name)}</td>'
            f'<td style="padding:9px 12px;border-top:1px solid {LINE};color:{INK};font-size:14px;font-weight:600">'
            f'{escape(value)}</td></tr>'
            for name, value in rows
        )
        table = (f'<table role="presentation" cellpadding="0" cellspacing="0" width="100%" style="margin:6px 0 18px;'
                 f'border:1px solid {LINE};border-radius:10px;border-collapse:separate;overflow:hidden">{cells}</table>')
    action = ""
    if button:
        action = (f'<p style="margin:4px 0 18px"><a href="{escape(button[1], quote=True)}" style="display:inline-block;'
                  f'padding:12px 22px;border-radius:9px;background:{BLUE};color:#ffffff;font-size:15px;'
                  f'font-weight:700;text-decoration:none">{escape(button[0])}</a></p>')
    closing = "".join(f'<p style="margin:0 0 10px;color:{MUTED};font-size:13px;line-height:1.5">{escape(line)}</p>'
                      for line in after)
    html = (
        '<!DOCTYPE html><html><body style="margin:0;padding:0;background:#f1f5f9">'
        '<table role="presentation" cellpadding="0" cellspacing="0" width="100%" style="background:#f1f5f9;'
        'padding:24px 12px;font-family:Segoe UI,Roboto,Helvetica,Arial,sans-serif"><tr><td align="center">'
        '<table role="presentation" cellpadding="0" cellspacing="0" width="100%" style="max-width:560px;'
        'background:#ffffff;border-radius:14px;overflow:hidden;border:1px solid #e2e8f0">'
        f'<tr><td style="background:{BLUE};padding:18px 24px;color:#ffffff">'
        '<div style="font-size:20px;font-weight:800;letter-spacing:-.02em">FixFlow AI</div>'
        '<div style="font-size:13px;opacity:.85">Residensi · Management office</div></td></tr>'
        '<tr><td style="padding:24px">'
        f'<h1 style="margin:0 0 14px;color:{INK};font-size:20px;line-height:1.3">{escape(title)}{label}</h1>'
        f'<p style="margin:0 0 12px;color:{INK};font-size:15px">Hello,</p>'
        f'{paragraphs}{table}{action}{closing}</td></tr>'
        f'<tr><td style="padding:14px 24px;background:#f8fafc;color:{MUTED};font-size:12px;border-top:1px solid {LINE}">'
        f'{escape(FOOTER)}</td></tr></table></td></tr></table></body></html>'
    )
    return "\n".join(text), html


def send_verification_email(to: str, link: str) -> None:
    text, html = layout(
        "Verify your email and set your password",
        ["An account was created for you on the FixFlow AI staff website.",
         "Open the link to verify your email and choose your password. It works once, for 48 hours."],
        button=("Verify email", link),
        after=["If you did not expect this email, you can ignore it."],
    )
    send_email(to, "FixFlow AI: verify your email and set your password", text, html)


def send_password_reset_email(to: str, link: str) -> None:
    """Forgot password (FR-31). Sent only to the account's own email, never shown on the website."""
    text, html = layout(
        "Reset your password",
        ["Someone asked to reset the password of your FixFlow AI account.",
         "Open the link to choose a new password. It works once, for 30 minutes."],
        button=("Choose a new password", link),
        after=["If you did not ask for this, ignore this email: your password stays the same."],
    )
    send_email(to, "FixFlow AI: reset your password", text, html)


# Reserved names (RFC 2606 / 6761) that can never receive mail. The demo logins use them (e.g. @fixflow.test).
RESERVED_DOMAINS = (".test", ".example", ".invalid", ".localhost")


def can_deliver(address: str) -> bool:
    """Mailpit (no SMTP login) catches every address. A real mail server cannot deliver to a reserved test domain,
    so sending there would only bounce back into the sender's mailbox."""
    if not load_settings().smtp_user:
        return True
    return not address.lower().rstrip(".").endswith(RESERVED_DOMAINS)
