"""Overdue job reminder (FR-32).

The backend checks every OVERDUE_CHECK_MINUTES (default 5; 0 turns it off). A job that is still open
(assigned, accepted or in progress) after its ticket's due time gets ONE email to the contractor company and one
to the staff member who assigned it. jobs.overdue_emailed_at records that, so a restart never sends it twice.

Run one check by hand (backend folder, Anaconda): python -m app.job_reminders
"""

import asyncio
import logging
import os
from datetime import UTC, datetime

import httpx
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import text

from app import holidays
from app.routers import announcements
from app import booking_sync
from app.audit import audit
from app.bookings import due_reminders
from app.bot.resident_language import for_resident
from app.bot.telegram_api import send_message
from app.bot.handlers import MALAYSIA_TIME, ticket_no
from app.db import get_engine
from app.escalation import escalate_overdue
from app.fees import run_reminders
from app.maintenance import run_schedule
from app.job_emails import (contractor_addresses, send_job_overdue_email, send_quietly, staff_address,
                            ticket_page)
from app.routers.jobs import OPEN_JOB_STATUSES, where_text
from app.sla import due_time

logger = logging.getLogger(__name__)
DEFAULT_MINUTES = 5

_OPEN_JOBS_SQL = """
SELECT j.id, j.complaint_id, j.company_id, j.assigned_by, cc.name AS company,
       c.created_at, c.urgency, c.sla_due_at, c.complaint_type, c.location, u.unit_no, u.block
FROM jobs j
JOIN complaints c ON c.id = j.complaint_id
JOIN contractor_companies cc ON cc.id = j.company_id
LEFT JOIN residents r ON r.id = c.resident_id
LEFT JOIN units u ON u.id = COALESCE(r.unit_id, c.unit_id)
WHERE j.status = ANY(:open) AND j.overdue_emailed_at IS NULL AND c.status NOT IN ('closed', 'rejected')
  AND (CAST(:only AS int[]) IS NULL OR j.id = ANY(CAST(:only AS int[])))
FOR UPDATE OF j SKIP LOCKED
"""


def check_minutes() -> int:
    """How often the backend checks, from OVERDUE_CHECK_MINUTES in .env. 0 (or a wrong value) = never."""
    try:
        return max(0, int(os.getenv("OVERDUE_CHECK_MINUTES", str(DEFAULT_MINUTES))))
    except ValueError:
        return 0


def send_overdue_reminders(now: datetime | None = None, only: list[int] | None = None) -> int:
    """Marks every newly overdue open job and emails about it. Returns how many jobs were overdue.
    only: check just these job ids (the tests use it, so they never touch real jobs)."""
    now = now or datetime.now(UTC)
    emails: list[tuple[str, dict[str, object]]] = []
    overdue = 0
    with get_engine().begin() as conn:  # the jobs are marked before any email goes out: never twice
        for job in conn.execute(text(_OPEN_JOBS_SQL), {"open": list(OPEN_JOB_STATUSES), "only": only}).all():
            due = due_time(job.created_at, job.urgency, job.sla_due_at)
            if now <= due:
                continue
            conn.execute(text("UPDATE jobs SET overdue_emailed_at = :t WHERE id = :j"), {"t": now, "j": job.id})
            overdue += 1
            audit(conn, "system", None, "job_overdue_email", f"job:{job.id}")
            details = {"ticket": ticket_no(job.complaint_id), "job_type": job.complaint_type or "not sorted",
                       "urgency": job.urgency or "normal",
                       "where": where_text(job.unit_no, job.block, job.location),
                       "due": f"{due.astimezone(MALAYSIA_TIME):%d %b %Y, %I:%M %p} (Malaysia time)",
                       "company": job.company}
            emails += [(address, details) for address in contractor_addresses(conn, job.company_id)]
            office = staff_address(conn, job.assigned_by)
            if office:
                emails.append((office, {**details, "office_link": ticket_page(job.complaint_id)}))
    for address, details in emails:
        send_quietly(send_job_overdue_email, address, **details)
    return overdue


async def reminder_loop(minutes: int) -> None:
    """Started with the backend (app/main.py). One failed check (database down) never stops the loop."""
    while True:
        try:
            await run_in_threadpool(send_overdue_reminders)
            await run_in_threadpool(escalate_overdue)  # FR-37: overdue tickets go to the managers, once
            await run_in_threadpool(run_schedule)  # FR-39: preventive maintenance visits that are due today
            await run_in_threadpool(run_reminders)  # FR-41: maintenance-fee reminders that are due now
            await run_in_threadpool(booking_sync.retry_failed)  # FR-52: calendar/email that failed before
            await run_in_threadpool(holidays.run_reopenings)  # FR-56: tell HQ a branch office has reopened
            await announcements.send_due()  # FR-49: announcements scheduled for now
            for chat_id, message in await run_in_threadpool(due_reminders):  # FR-48: bookings tomorrow
                try:
                    await send_message(chat_id, await for_resident(chat_id, message))  # FR-51
                except httpx.HTTPError as error:
                    logger.warning("Booking reminder not sent: %s", type(error).__name__)
        except Exception as error:  # noqa: BLE001
            logger.warning("Overdue job check failed: %s", type(error).__name__)
        await asyncio.sleep(minutes * 60)


if __name__ == "__main__":
    print(f"Overdue jobs found now: {send_overdue_reminders()}")
    print(f"Tickets escalated now: {escalate_overdue()}")
    print(f"Maintenance visits made now: {run_schedule()}")
    print(f"Fee reminders now: {run_reminders()}")
