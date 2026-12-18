"""JMB contractor jobs (FR-24). Design: docs/WORKFLOWS.md 4.1.

A contractor only ever sees their own company's jobs (NFR-01): the company comes from the login, never from the
request, and a job of another company answers 404 as if it did not exist.
Contractors see the unit, the area and the job note only: never the resident's name, Telegram id or own words (PDPA).
"""

import logging
from datetime import UTC, datetime
from typing import Any, Literal

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy import Connection, text

from app import photos
from app.audit import audit
from app.bot.handlers import MESSAGES, ticket_no
from app.bot.resident_language import for_resident
from app.bot.telegram_api import send_message
from app.config import load_settings
from app.db import get_db, get_engine
from app.paging import PageArg, SizeArg, answer, window
from app.deps import CurrentUser, require_roles
from app.job_emails import send_job_step_email, send_quietly, staff_address, ticket_page
from app.ai.same_problem import linked_chats
from app.sla import due_time, is_overdue

logger = logging.getLogger(__name__)

contractor_only = require_roles("contractor")
# Every route in this file is for JMB contractors only (checked on the server, NFR-01).
router = APIRouter(prefix="/jobs", tags=["jobs"], dependencies=[Depends(contractor_only)])

# The only steps a contractor may take, in this order. Staff closing the ticket sets "verified" (the work was done)
# or "cancelled" (closed before the work was done).
NEXT_STEP = {"assigned": "accepted", "accepted": "in_progress", "in_progress": "done"}
# What the ticket shows when the job moves on, and what the bot tells the resident.
TICKET_STATUS = {"accepted": "assigned", "in_progress": "in_progress", "done": "done"}
BOT_MESSAGE = {"in_progress": "job_in_progress", "done": "job_done"}
FINISHED_TICKET = ("closed", "rejected")

_JOBS_SQL = """
SELECT j.id, j.complaint_id, j.status, j.contractor_note, j.photo_path IS NOT NULL AS has_photo, j.updated_at,
       c.complaint_type, c.urgency, c.location, c.job_note, c.created_at, c.sla_due_at, c.status AS ticket_status,
       u.unit_no, u.block, p.name AS property, count(*) OVER () AS total_count
FROM jobs j
JOIN complaints c ON c.id = j.complaint_id
JOIN properties p ON p.id = c.property_id  -- FR-44: a company may work for several properties
LEFT JOIN residents r ON r.id = c.resident_id
LEFT JOIN units u ON u.id = COALESCE(r.unit_id, c.unit_id)
WHERE j.company_id = :company AND (CAST(:state AS text) IS NULL
       OR (:state = 'open') = (j.status = ANY(CAST(:open_statuses AS text[]))))
ORDER BY (j.status IN ('done', 'verified', 'cancelled')), j.id DESC
LIMIT :limit OFFSET :offset
"""
JOBS_LIMIT = 100


OPEN_JOB_STATUSES = ("assigned", "accepted", "in_progress")


def where_text(unit_no: str | None, block: str | None, location: str | None) -> str:
    """Where the contractor must go. A common-area job shows only the block: the unit is the reporting resident's
    home, which the contractor does not need (privacy) and which is not where the problem is. The job note says
    the exact place. A ticket logged by staff may have no unit at all."""
    if location == "common_area" or (unit_no is None and location != "own_unit"):
        return f"Block {block} – common area (see the job note)" if block else "Common area (see the job note)"
    if unit_no is None:
        return "No unit given"
    return f"{unit_no} (Block {block})"


def _company(user: CurrentUser) -> int:
    if user.company_id is None:  # a contractor login must belong to a panel company
        raise HTTPException(status_code=403, detail="This login is not linked to a company.")
    return user.company_id


@router.get("")
def my_jobs(state: Literal["open", "finished"] | None = None, page: int | None = PageArg, page_size: int = SizeArg,
            conn: Connection = Depends(get_db), user: CurrentUser = Depends(contractor_only)) -> Any:
    """This contractor company's jobs: open ones first, newest first. state = only open (assigned, accepted,
    in progress) or only finished (done, verified, cancelled) jobs (app/paging.py for ?page)."""
    sql = _JOBS_SQL
    params = {"company": _company(user), "state": state, "open_statuses": list(OPEN_JOB_STATUSES),
              **window(page, page_size, JOBS_LIMIT)}
    rows = conn.execute(text(sql), params).mappings().all()
    now = datetime.now(UTC)
    items = [
        {
            "id": r["id"],
            "ticket": ticket_no(r["complaint_id"]),
            "status": r["status"],
            "next_step": NEXT_STEP.get(r["status"]),
            "type": r["complaint_type"],
            "urgency": r["urgency"],
            "where": where_text(r["unit_no"], r["block"], r["location"]),
            "property": r["property"],
            # The office's due time for the ticket (app/sla.py). Overdue only while still open.
            "due_at": due_time(r["created_at"], r["urgency"], r["sla_due_at"]),
            "overdue": r["status"] in OPEN_JOB_STATUSES and is_overdue(r["created_at"], r["urgency"],
                                                                       r["ticket_status"], now, r["sla_due_at"]),
            "job_note": r["job_note"],
            "contractor_note": r["contractor_note"],
            "has_photo": r["has_photo"],
            "reported_at": r["created_at"],
            "updated_at": r["updated_at"],
        }
        for r in rows
    ]
    return answer(conn, sql, params, rows, items, page, page_size)


class StepIn(BaseModel):
    status: Literal["accepted", "in_progress", "done"]
    note: str | None = Field(default=None, max_length=1000, description="Needed for done: what was fixed")


class StepOut(BaseModel):
    ticket: str
    status: str
    sent_to_resident: bool
    others_told: int = 0  # residents whose reports of the same problem were joined to this ticket (FR-30)


def _own_job(conn: Connection, job_id: int, company_id: int) -> Any:
    """The job, locked, only if it belongs to this company. Another company's job looks like it does not exist."""
    row = conn.execute(
        text("SELECT j.id, j.status, j.complaint_id, j.assigned_by, c.status AS ticket_status, r.telegram_chat_id, "
             "cc.name "
             "FROM jobs j JOIN complaints c ON c.id = j.complaint_id LEFT JOIN residents r ON r.id = c.resident_id "
             "JOIN contractor_companies cc ON cc.id = j.company_id "
             "WHERE j.id = :j AND j.company_id = :co FOR UPDATE OF j, c"),
        {"j": job_id, "co": company_id},
    ).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Job not found.")
    if row.ticket_status in FINISHED_TICKET:
        raise HTTPException(status_code=409, detail="This ticket is already closed.")
    return row


def _step(job_id: int, user: CurrentUser, body: StepIn) -> Any:
    note = (body.note or "").strip() or None
    if body.status == "done" and not note:
        raise HTTPException(status_code=422, detail="Write what was fixed before marking the job done.")
    with get_engine().begin() as conn:
        job = _own_job(conn, job_id, _company(user))
        if NEXT_STEP.get(job.status) != body.status:
            raise HTTPException(status_code=409, detail=f"This job is '{job.status}': it cannot go to '{body.status}'.")
        conn.execute(
            text("UPDATE jobs SET status = :s, contractor_note = COALESCE(:n, contractor_note), updated_at = now() "
                 "WHERE id = :j"),
            {"s": body.status, "n": note, "j": job_id},
        )
        conn.execute(text("UPDATE complaints SET status = :s WHERE id = :c"),
                     {"s": TICKET_STATUS[body.status], "c": job.complaint_id})
        conn.execute(
            text("INSERT INTO complaint_events (complaint_id, actor_type, actor_id, event, detail) "
                 "VALUES (:c, 'contractor', :u, :e, :d)"),
            {"c": job.complaint_id, "u": user.id, "e": f"job_{body.status}", "d": note},
        )
        audit(conn, "contractor", user.id, f"job_{body.status}", f"job:{job_id}")
        return job, linked_chats(conn, job.complaint_id), staff_address(conn, job.assigned_by), note


@router.post("/{job_id}/status")
async def update_status(job_id: int, body: StepIn, background: BackgroundTasks,
                        user: CurrentUser = Depends(contractor_only)) -> StepOut:
    """Accept -> in progress -> done (with a note). The bot tells the resident when work starts and ends, and the
    staff member who assigned the job gets an email at every step (FR-32)."""
    job, others, office, note = await run_in_threadpool(_step, job_id, user, body)
    ticket = ticket_no(job.complaint_id)
    if office:
        background.add_task(send_quietly, send_job_step_email, office, ticket=ticket, company=job.name,
                            step=body.status, note=note, link=ticket_page(job.complaint_id))
    sent, others_told = False, 0
    if body.status in BOT_MESSAGE:
        message = MESSAGES[BOT_MESSAGE[body.status]].format(ticket=ticket, company=job.name)
        sent = await _tell(job.telegram_chat_id, message, ticket)  # staff-logged tickets have no chat
        for chat_id in others:  # FR-30: everyone who reported the same problem
            others_told += await _tell(chat_id, message, ticket)
    return StepOut(ticket=ticket, status=body.status, sent_to_resident=sent, others_told=others_told)


async def _tell(chat_id: int | None, message: str, ticket: str) -> bool:
    if chat_id is None:
        return False
    try:
        await send_message(chat_id, await for_resident(chat_id, message))  # FR-51: + Mandarin/Tamil copy
        return True
    except httpx.HTTPError as error:
        logger.warning("Message for %s not sent: %s", ticket, type(error).__name__)
        return False


def _save_job_photo(job_id: int, user: CurrentUser, data: bytes) -> None:
    if photos.image_type(data) is None:
        raise HTTPException(status_code=415, detail="Send a JPEG or PNG photo.")
    with get_engine().begin() as conn:
        job = _own_job(conn, job_id, _company(user))
        if job.status not in ("in_progress", "done"):
            raise HTTPException(status_code=409, detail="Add the photo when the work has started.")
        old = conn.execute(text("SELECT photo_path FROM jobs WHERE id = :j"), {"j": job_id}).scalar()
        name = photos.save_photo(data)
        try:
            conn.execute(text("UPDATE jobs SET photo_path = :p, updated_at = now() WHERE id = :j"),
                         {"p": name, "j": job_id})
            audit(conn, "contractor", user.id, "job_photo", f"job:{job_id}")
        except Exception:
            photos.delete_photo(name)  # not saved: do not leave the file behind
            raise
    if old:
        photos.delete_photo(old)  # only after the new photo is saved


@router.post("/{job_id}/photo", status_code=204)
async def upload_photo(job_id: int, request: Request, user: CurrentUser = Depends(contractor_only)) -> None:
    """A "work done" photo, sent as the raw image (Content-Type image/jpeg or image/png), at most 5 MB.
    The type is checked from the file's first bytes and the file gets a random name (app/photos.py)."""
    limit = load_settings().max_photo_bytes
    if int(request.headers.get("content-length") or 0) > limit:
        raise HTTPException(status_code=413, detail="The photo is too big (5 MB at most).")
    data = b""
    async for chunk in request.stream():
        data += chunk
        if len(data) > limit:
            raise HTTPException(status_code=413, detail="The photo is too big (5 MB at most).")
    await run_in_threadpool(_save_job_photo, job_id, user, data)
