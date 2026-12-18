"""Sends email through SMTP, as plain text plus a designed HTML version (FR-29, FR-32).

- Development (default): Mailpit at 127.0.0.1:1025, no login. Read the mail at http://localhost:8025.
- Real email (optional): set SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD and SMTP_TLS=true in .env,
  e.g. Gmail: smtp.gmail.com, 587, your Gmail address and a Google *app password* (not your normal password).

layout() uses the dashboard's palette for the header, message, optional details and action.
All values are HTML-escaped, and the HTML uses inline styles and tables only, because mail apps (Gmail, Outlook)
remove <style> blocks and scripts. No images, so nothing is loaded from the internet when the email is opened.
"""

import smtplib
import ssl
from email.message import EmailMessage
from html import escape

from app.config import load_settings

FOOTER = "HuniOne · Demo project with mock data"
# Match frontend/app/assets/main.css. Email readers cannot use the dashboard stylesheet.
SKY, STONE, GOLD = "#d2dfe9", "#e9e0cb", "#ffb329"
INK, ACCENT, MUTED, LINE = "#191c21", "#202329", "#505965", "#e4e6e9"
FONT = "Segoe UI,Roboto,Helvetica,Arial,sans-serif"
TONES = {"emergency": "#dc2626", "high": "#a43600", "normal": "#006659", "low": "#08684a",
         "overdue": "#dc2626", "cancelled": MUTED, "done": "#08684a", "closed": "#08684a"}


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


def _paragraph(line: str) -> str:
    content = escape(line).replace("\n", "<br>")
    return f'<p style="margin:0 0 12px">{content}</p>'


def layout(title: str, lines: list[str], rows: list[tuple[str, str]] = (), button: tuple[str, str] | None = None,
           tone: str | None = None, after: list[str] = (), *, property_name: str | None = None,
           greeting: str = "Hello,") -> tuple[str, str]:
    """Returns (plain text, HTML) for one email.

    title: the heading. lines: short paragraphs before the details. rows: (label, value) pairs.
    button: (text, link). tone: a TONES key that adds a coloured label next to the heading. after: closing lines.
    Only show a property when the caller knows which office the message belongs to.
    """
    width = max((len(label) for label, _ in rows), default=0) + 2
    text = [property_name, ""] if property_name else []
    text += [greeting, "", *lines]
    if rows:
        text += [""] + [f"{label + ':':<{width}}{value}" for label, value in rows]
    if button:
        text += ["", f"{button[0]}: {button[1]}"]
    if after:
        text += ["", *after]
    text += ["", FOOTER, ""]

    office = ""
    if property_name:
        office = (
            f'<p style="margin:0 0 7px;color:{MUTED};font-size:12px;line-height:18px;font-weight:700;'
            f'letter-spacing:1.2px;text-transform:uppercase"><span style="color:{GOLD};font-size:17px">'
            f'&#9679;</span>&nbsp; {escape(property_name)}</p>'
        )
    label = ""
    if tone in TONES:
        label = (f'<span style="display:inline-block;margin-left:8px;padding:3px 10px;border-radius:999px;'
                 f'background-color:{TONES[tone]};color:#ffffff;font-size:12px;line-height:18px;'
                 f'font-weight:700;vertical-align:middle;'
                 f'text-transform:uppercase;letter-spacing:.04em">{escape(tone)}</span>')

    paragraphs = "".join(_paragraph(line) for line in [greeting, *lines])
    table = ""
    if rows:
        cells = []
        for index, (name, value) in enumerate(rows):
            border = f"border-top:1px solid {LINE};" if index else ""
            cells.append(
                f'<tr><th scope="row" width="34%" style="{border}padding:12px 15px;text-align:left;'
                f'color:{MUTED};font-size:14px;font-weight:400;vertical-align:top">{escape(name)}</th>'
                f'<td style="{border}padding:12px 15px;color:{INK};font-size:14px;font-weight:600;'
                f'word-wrap:break-word">{escape(value)}</td></tr>'
            )
        table = (
            f'<table cellpadding="0" cellspacing="0" width="100%" bgcolor="#f7f8fa" style="table-layout:fixed;'
            f'font-family:{FONT};line-height:20px;border:1px solid {LINE};border-radius:13px;'
            f'border-collapse:separate;margin:20px 0 0">{"".join(cells)}</table>'
        )
    action = ""
    if button:
        action = (
            f'<table role="presentation" cellpadding="0" cellspacing="0" width="100%" style="margin-top:22px">'
            f'<tr><td align="center" bgcolor="{ACCENT}" style="border-radius:12px;mso-padding-alt:14px 16px">'
            f'<a href="{escape(button[1], quote=True)}" style="display:block;padding:14px 16px;border-radius:12px;'
            f'color:#ffffff;font-family:{FONT};font-size:16px;font-weight:600;line-height:22px;'
            f'text-decoration:none">{escape(button[0])}'
            f'&nbsp; <span aria-hidden="true" style="color:{GOLD};font-size:19px">&#8594;</span></a></td></tr></table>'
        )
    closing = "".join(
        f'<p style="margin:16px 0 0;color:{MUTED};font-size:14px;line-height:21px">{escape(line)}</p>' for line in after
    )

    # Three small towers form the brand mark without fetching a remote logo.
    window = '<span style="display:block;width:4px;height:2px;margin:0 2px 3px;background-color:#fff">&nbsp;</span>'
    mark = "".join(
        f'<span style="display:inline-block;width:8px;padding-top:4px;margin:0 1px;'
        f'background-color:#efa009;border-radius:3px 1px 0 0;vertical-align:bottom">{window * floors}</span>'
        for floors in (3, 5, 4)
    )
    # Solid background colours keep the card and button readable if gradients are stripped.
    html = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"></head>
<body style="margin:0;padding:0;background-color:{SKY}">
<table role="presentation" cellpadding="0" cellspacing="0" width="100%" bgcolor="{SKY}"
       style="background-image:linear-gradient(180deg,{SKY},#e4e7e8 50%,{STONE})">
<tr><td align="center" style="padding:28px 10px">
<!--[if mso]><table role="presentation" width="580" cellpadding="0" cellspacing="0"><tr><td><![endif]-->
<table role="presentation" cellpadding="0" cellspacing="0" width="100%" bgcolor="#ffffff"
       style="max-width:580px;table-layout:fixed;border-radius:20px;border-collapse:separate;
              box-shadow:0 8px 28px #20314a12;font-family:{FONT};color:{INK};word-wrap:break-word">
  <tr><td style="padding:22px 5%;border-bottom:1px solid {LINE}">
    <table role="presentation" cellpadding="0" cellspacing="0" width="100%" style="font-family:{FONT}">
      <tr><td width="39" aria-hidden="true" style="font-size:0;line-height:0">
        <span style="display:inline-block;padding-bottom:1px;border-bottom:2px solid #efa009">{mark}</span>
      </td>
      <td style="font-size:21px;line-height:28px;letter-spacing:-.7px;font-weight:800;color:{INK};
                 white-space:nowrap">HuniOne</td>
      <td align="right" style="padding-left:8px;color:{MUTED};font-size:13px;line-height:18px">Management office</td></tr>
    </table>
  </td></tr>
  <tr><td style="padding:26px 5% 28px;font-family:{FONT};font-size:15px;line-height:23px;color:{INK}">
    {office}
    <h1 style="margin:0 0 16px;color:{INK};font-size:25px;letter-spacing:-.7px;line-height:31px">{escape(title)}{label}</h1>
    {paragraphs}{table}{action}{closing}
  </td></tr>
  <tr><td align="center" bgcolor="#f7f8fa" style="padding:15px 5%;color:{MUTED};font-size:12px;
          line-height:18px;border-top:1px solid {LINE};border-radius:0 0 20px 20px">{escape(FOOTER)}</td></tr>
</table>
<!--[if mso]></td></tr></table><![endif]-->
</td></tr></table></body></html>"""
    return "\n".join(text), html


def send_verification_email(to: str, link: str) -> None:
    text, html = layout(
        "Verify your email and set your password",
        ["An account was created for you on the HuniOne staff website.",
         "Open the link to verify your email and choose your password. It works once, for 48 hours."],
        button=("Verify email", link),
        after=["If you did not expect this email, you can ignore it."],
    )
    send_email(to, "HuniOne: verify your email and set your password", text, html)


def send_password_reset_email(to: str, link: str) -> None:
    """Forgot password (FR-31). Sent only to the account's own email, never shown on the website."""
    text, html = layout(
        "Reset your password",
        ["Someone asked to reset the password of your HuniOne account.",
         "Open the link to choose a new password. It works once, for 30 minutes."],
        button=("Choose a new password", link),
        after=["If you did not ask for this, ignore this email: your password stays the same."],
    )
    send_email(to, "HuniOne: reset your password", text, html)


# Reserved names (RFC 2606 / 6761) that can never receive mail. The demo logins use them (e.g. @fixflow.test).
RESERVED_DOMAINS = (".test", ".example", ".invalid", ".localhost")


def can_deliver(address: str) -> bool:
    """Mailpit (no SMTP login) catches every address. A real mail server cannot deliver to a reserved test domain,
    so sending there would only bounce back into the sender's mailbox."""
    if not load_settings().smtp_user:
        return True
    return not address.lower().rstrip(".").endswith(RESERVED_DOMAINS)
