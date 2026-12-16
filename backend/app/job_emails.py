"""Emails about JMB contractor jobs (FR-29, FR-32).

To the contractor company (its verified contractor logins):
- new job             staff assign a job
- job overdue         once, when the due time passes and the job is not done (app/job_reminders.py)
- job closed          staff close the ticket after the work was done ("checked, thank you")
- job cancelled       staff close the ticket before the work was done

To the staff member who assigned the job:
- contractor accepted / started / finished the job
- job overdue         the same reminder, with a link to the ticket

Only what is needed to plan the work: never the resident's name, phone, Telegram id or message, and no job note
(email leaves FixFlow, so those details stay behind the login). The contractor's own note goes only to the office.
"""

import logging
from collections.abc import Callable

from sqlalchemy import Connection, text

from app.config import load_settings
from app.mailer import can_deliver, layout, send_email

logger = logging.getLogger(__name__)

STEP_WORDS = {
    "accepted": ("accepted", "has accepted the job. They will plan the visit."),
    "in_progress": ("started", "has started the work."),
    "done": ("finished", "has marked the job done. Check the work, then close the ticket."),
}


def contractor_addresses(conn: Connection, company_id: int) -> list[str]:
    """The company's verified contractor logins that mail can reach."""
    emails = conn.execute(
        text("SELECT email FROM staff_users WHERE role = 'contractor' AND company_id = :co AND email_verified "
             "ORDER BY id"),
        {"co": company_id},
    ).scalars().all()
    return [email for email in emails if can_deliver(email)]


def staff_address(conn: Connection, user_id: int) -> str | None:
    """The email of the staff member (or admin) who assigned a job, if it is verified and mail can reach it."""
    email = conn.execute(
        text("SELECT email FROM staff_users WHERE id = :u AND role IN ('staff', 'admin') AND email_verified"),
        {"u": user_id},
    ).scalar()
    return email if email and can_deliver(email) else None


def send_quietly(send: Callable[..., None], to: str, **details: object) -> None:
    """Runs after the answer (a background task). The work is already saved, so a mail error is only logged."""
    try:
        send(to, **details)
    except Exception as error:  # noqa: BLE001 - SMTP down, wrong settings: never undo the work
        logger.warning("%s for %s not sent: %s", send.__name__, details.get("ticket"), type(error).__name__)


def _jobs_page() -> str:
    return f"{load_settings().web_base_url}/jobs"


def ticket_page(complaint_id: int) -> str:
    return f"{load_settings().web_base_url}/complaints/{complaint_id}"


def _job_rows(ticket: str, job_type: str, urgency: str, where: str, due: str) -> list[tuple[str, str]]:
    return [("Job", ticket), ("Type", job_type.capitalize()), ("Urgency", urgency.capitalize()), ("Where", where),
            ("Due by", due)]


def send_new_job_email(to: str, ticket: str, job_type: str, urgency: str, where: str, due: str) -> None:
    """Tells a JMB contractor that the office assigned their company a new job."""
    text, html = layout(
        f"New job {ticket}",
        ["The JMB management office has assigned your company a new job."],
        _job_rows(ticket, job_type, urgency, where, due),
        ("Open my jobs", _jobs_page()),
        tone=urgency,
        after=["Log in to see the job note and update it. For an emergency the office will also phone you."],
    )
    send_email(to, f"FixFlow AI: new job {ticket} ({urgency})", text, html)


def send_job_overdue_email(to: str, ticket: str, job_type: str, urgency: str, where: str, due: str,
                           company: str, office_link: str | None = None) -> None:
    """The due time passed and the job is not done. office_link set = the copy for the staff member."""
    if office_link:
        lines = [f"{company} has not finished this job and it is now past its due time."]
        button, after = ("Open the ticket", office_link), ["Phone the company if the work has not started."]
    else:
        lines = ["This job is now past its due time and is not marked done yet."]
        button = ("Open my jobs", _jobs_page())
        after = ["Please update the job, or phone the management office if you are delayed."]
    text, html = layout(f"Job {ticket} is overdue", lines, _job_rows(ticket, job_type, urgency, where, due),
                        button, tone="overdue", after=after)
    send_email(to, f"FixFlow AI: job {ticket} is overdue", text, html)


def send_job_closed_email(to: str, ticket: str, finished: bool) -> None:
    """Staff closed the ticket: after the work (checked) or before it was done (cancelled)."""
    if finished:
        title, tone = f"Job {ticket} checked and closed", "closed"
        lines = ["The management office has checked the work and closed the ticket. Thank you."]
        subject = f"FixFlow AI: job {ticket} closed - thank you"
    else:
        title, tone = f"Job {ticket} cancelled", "cancelled"
        lines = ["The management office has closed this ticket, so the job is no longer needed.",
                 "Please do not go to site for it. Phone the office if you were already on the way."]
        subject = f"FixFlow AI: job {ticket} cancelled"
    text, html = layout(title, lines, [("Job", ticket)], ("Open my jobs", _jobs_page()), tone=tone)
    send_email(to, subject, text, html)


def send_job_step_email(to: str, ticket: str, company: str, step: str, note: str | None, link: str) -> None:
    """To the staff member who assigned the job: the contractor accepted, started or finished it."""
    word, sentence = STEP_WORDS[step]
    rows = [("Job", ticket), ("Contractor", company)]
    if note:
        rows.append(("Contractor's note", note))
    text, html = layout(f"{company} {word} job {ticket}", [f"{company} {sentence}"], rows,
                        ("Open the ticket", link), tone="done" if step == "done" else None)
    send_email(to, f"FixFlow AI: {ticket} {word} by {company}", text, html)
