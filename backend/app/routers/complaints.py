"""Staff ticket monitoring and decisions (FR-21 to FR-23). Design: docs/WORKFLOWS.md, sections 2-3.

Every filter value is checked against an allow-list and passed to SQL as a parameter (NFR-04).
Resident text is returned as plain text; the website shows it with {{ }} only (never v-html).
Telegram ids, names and phone numbers are never returned (PDPA).
"""

import logging
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated, Any, Literal

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, StringConstraints, field_validator
from sqlalchemy import Connection, text

from app.ai.rules import find_emergencies
from app.ai.same_problem import linked_chats
from app.ai.workflow import DecisionError, decide, process_complaint
from app.audit import audit
from app.bot.handlers import MESSAGES, ticket_no
from app.bot.resident_language import for_resident
from app.bot.telegram_api import send_message
from app.db import get_db, get_engine
from app.deps import CurrentUser, require_roles
from app.job_emails import contractor_addresses, send_job_closed_email, send_new_job_email, send_quietly
from app.photos import MEDIA_TYPES, UPLOAD_DIR
from app.routers.jobs import where_text
from app.paging import PageArg, SizeArg, answer, window
from app.properties import current_property, ticket_access
from app.sla import FINISHED_STATUSES, due_time, is_overdue, overdue_sql, queue_order_sql

logger = logging.getLogger(__name__)
MALAYSIA_TIME = timezone(timedelta(hours=8))
LIST_LIMIT = 200

# Every route in this file is for staff and admins only (checked on the server, NFR-01).
staff_only = require_roles("staff", "admin")
# FR-44: every /complaints/{complaint_id}/... route also checks the ticket is in a property this login may open.
router = APIRouter(prefix="/complaints", tags=["complaints"], dependencies=[Depends(staff_only), Depends(ticket_access)])

Tab = Literal["active", "approval", "staff", "auto_replied", "closed"]
Status = Literal["new", "not_sorted", "auto_replied", "open", "waiting_approval", "approved", "rejected",
                 "assigned", "in_progress", "done", "closed", "linked"]
Urgency = Literal["low", "normal", "high", "emergency"]
ComplaintType = Literal["plumbing", "electrical", "lift", "security", "cleanliness", "facilities", "noise",
                        "renovation", "other"]
Block = Annotated[str, StringConstraints(pattern=r"^[A-Z]$")]  # a block or, in landed estates, a street

_TICKET = re.compile(r"^\s*(?:FF-?)?0*(\d{1,9})\s*$", re.IGNORECASE)

# Finished tickets: no due time, not in the queue. "linked" reports are worked on through their main ticket (FR-30).
DONE_STATUSES = FINISHED_STATUSES  # auto_replied, closed, rejected, linked

_LIST_SQL = """
SELECT c.id, c.created_at, c.sla_due_at, c.closed_at, c.urgency, c.complaint_type, c.location, c.route, c.status,
       c.text, c.text_en, c.language, c.input_kind, c.source, c.photo_path IS NOT NULL AS has_photo, u.unit_no, u.block, c.feedback, c.reopened_count,
       count(*) OVER () AS total_count, c.owner_id, c.escalated_at, own.email AS owner_email,
       (SELECT count(*) FROM complaints l WHERE l.same_as = c.id AND l.status = 'linked') AS also_reported,
       (SELECT cc.name FROM jobs j JOIN contractor_companies cc ON cc.id = j.company_id
        WHERE j.complaint_id = c.id ORDER BY j.id DESC LIMIT 1) AS company
FROM complaints c
LEFT JOIN residents r ON r.id = c.resident_id
LEFT JOIN units u ON u.id = COALESCE(r.unit_id, c.unit_id)  -- staff-logged tickets keep the unit themselves
LEFT JOIN staff_users own ON own.id = c.owner_id  -- FR-37: the responsible staff member
WHERE {where}
ORDER BY {order}
LIMIT :limit OFFSET :offset
"""

# The board's columns (docs/WORKFLOWS.md, section 3). Each column is asked for separately, one page at a time.
COLUMN_STATUSES = {"progress": ("assigned", "in_progress", "done", "approved"), "approval": ("waiting_approval",)}
Column = Literal["open", "progress", "approval"]
Extra = Literal["overdue", "today"]


def _now() -> datetime:
    return datetime.now(UTC)


def _due(row: Any) -> datetime | None:
    return None if row.status in DONE_STATUSES else due_time(row.created_at, row.urgency, row.sla_due_at)


@router.get("")
def list_complaints(
    tab: Tab = "active",
    status: Status | None = None,
    urgency: Urgency | None = None,
    type: ComplaintType | None = None,  # noqa: A002 - query name shown on the website
    block: Block | None = None,
    q: str | None = Query(default=None, max_length=100, description="Ticket number (FF-000123) or words"),
    column: Column | None = None,
    extra: Extra | None = None,
    mine: bool = False,
    limit: int = Query(default=LIST_LIMIT, ge=1, le=LIST_LIMIT),
    page: int | None = PageArg,
    page_size: int = SizeArg,
    conn: Connection = Depends(get_db),
    user: CurrentUser = Depends(staff_only),
    property_id: int = Depends(current_property),
) -> Any:
    """The ticket queue: emergencies first, then overdue, then the soonest due time (app/sla.py), ticket id last.
    The Closed list is newest-closed first instead. The database filters and sorts ALL matching tickets before a
    page is cut out, so an old open emergency is always on page 1 (app/paging.py).
    column = one board column (open / progress / approval); extra = overdue, or reported today (Malaysia time)."""
    where = ["c.property_id = :property"]  # FR-44: only the selected property
    params: dict[str, Any] = {**window(page, page_size, limit), "done": list(DONE_STATUSES), "property": property_id}
    number = _TICKET.match(q) if q else None
    if number:  # a ticket number finds the ticket in any tab (also a report joined to another ticket)
        pass
    elif tab == "active":
        where.append("c.status <> ALL(:done)")
    elif tab == "approval":
        where.append("c.route = 'approval'")
    elif tab == "staff":
        where.append("c.route = 'staff' AND c.status <> ALL(:done)")
    elif tab == "auto_replied":
        where.append("c.status = 'auto_replied'")
    else:  # closed
        where.append("c.status IN ('closed', 'rejected')")
    for name, value in (("status", status), ("urgency", urgency), ("complaint_type", type), ("block", block)):
        if value:
            field = "u.block" if name == "block" else f"c.{name}"
            where.append(f"{field} = :{name}")  # column names come from this fixed list, never from the user
            params[name] = value
    if mine:  # FR-37: only the tickets I am responsible for
        where.append("c.owner_id = :me")
        params["me"] = user.id
    if column == "open":
        where.append("c.status <> ALL(:board_other)")
        params["board_other"] = [s for statuses in COLUMN_STATUSES.values() for s in statuses]
    elif column:
        where.append("c.status = ANY(:column_statuses)")
        params["column_statuses"] = list(COLUMN_STATUSES[column])
    if extra == "overdue":
        where.append(overdue_sql())
    elif extra == "today":
        where.append("(c.created_at AT TIME ZONE 'Asia/Kuala_Lumpur')::date "
                     "= (now() AT TIME ZONE 'Asia/Kuala_Lumpur')::date")
    if q and q.strip():
        if number:
            where.append("c.id = :ticket_id")
            params["ticket_id"] = int(number.group(1))
        else:
            where.append("position(lower(:words) in lower(c.text)) > 0")  # no LIKE: % and _ stay plain text
            params["words"] = q.strip()

    newest_closed = tab == "closed" and not number
    order = "COALESCE(c.closed_at, c.created_at) DESC, c.id DESC" if newest_closed else queue_order_sql()
    sql = _LIST_SQL.format(where=" AND ".join(where), order=order)
    rows = conn.execute(text(sql), params).all()
    now = _now()
    items = [
        {
            "id": r.id,
            "ticket": ticket_no(r.id),
            "created_at": r.created_at,
            "closed_at": r.closed_at,
            "due_at": _due(r),
            "overdue": is_overdue(r.created_at, r.urgency, r.status, now, r.sla_due_at),
            "urgency": r.urgency,
            "type": r.complaint_type,
            "unit": r.unit_no,
            "block": r.block,
            "location": r.location,
            "route": r.route,
            "status": r.status,
            "company": r.company,
            "has_photo": r.has_photo,
            "source": r.source,
            "reports": 1 + r.also_reported,  # FR-30: residents who reported this same problem
            "feedback": r.feedback,  # FR-33: fixed / not_fixed / None (not answered)
            "reopened": r.reopened_count,
            "owner": r.owner_email,  # FR-37
            "escalated": r.escalated_at is not None and r.status not in DONE_STATUSES,
            "preview": (r.text_en or r.text)[:80],  # FR-51: staff read the English of a Mandarin/Tamil message
            "language": r.language,
            "input_kind": r.input_kind,
        }
        for r in rows
    ]
    return answer(conn, sql, params, rows, items, page, page_size)


@router.get("/summary")
def summary(conn: Connection = Depends(get_db), property_id: int = Depends(current_property)) -> dict[str, int]:
    """The count tiles at the top of the monitoring screen (the selected property only)."""
    rows = conn.execute(
        text("SELECT created_at, sla_due_at, urgency, status FROM complaints WHERE status <> ALL(:done) "
             "AND property_id = :p"),
        {"done": list(DONE_STATUSES), "p": property_id},
    ).all()
    now = _now()
    start_of_day = datetime.now(MALAYSIA_TIME).replace(hour=0, minute=0, second=0, microsecond=0)
    auto_replied_today = conn.execute(
        text("SELECT count(*) FROM complaints WHERE status = 'auto_replied' AND created_at >= :d AND property_id = :p"),
        {"d": start_of_day, "p": property_id},
    ).scalar_one()
    feedback = conn.execute(  # FR-33: answers to "is it fixed?" in the last 30 days (every answer counts)
        text("SELECT count(*) FILTER (WHERE event = 'feedback_fixed') AS fixed, count(*) AS answered "
             "FROM complaint_events e JOIN complaints c ON c.id = e.complaint_id "
             "WHERE e.event IN ('feedback_fixed', 'feedback_not_fixed') "
             "AND e.created_at > now() - interval '30 days' AND c.property_id = :p"), {"p": property_id}
    ).one()
    return {
        "open": len(rows),
        "fixed_30d": feedback.fixed,
        "answered_30d": feedback.answered,
        "emergency": sum(r.urgency == "emergency" for r in rows),
        "waiting_approval": sum(r.status == "waiting_approval" for r in rows),
        "overdue": sum(is_overdue(r.created_at, r.urgency, r.status, now, r.sla_due_at) for r in rows),
        "auto_replied_today": auto_replied_today,
    }


Source = Literal["phone", "walk_in", "guardhouse"]
_UNIT = re.compile(r"^[A-Z]-\d{2}-\d{2}$")


class LogIn(BaseModel):
    """A complaint that reached the office without Telegram (no signal, no internet, the bot is down)."""

    source: Source
    unit: str | None = Field(default=None, max_length=10, description="e.g. A-12-03; empty for a common-area report")
    text: str = Field(min_length=1, max_length=2000)

    @field_validator("text")
    @classmethod
    def not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Write what the person reported.")
        return value

    @field_validator("unit")
    @classmethod
    def unit_format(cls, value: str | None) -> str | None:
        value = (value or "").strip().upper() or None
        if value is not None and not _UNIT.match(value):
            raise ValueError("Write the unit like A-12-03, or leave it empty.")
        return value


class LoggedOut(BaseModel):
    id: int
    ticket: str
    emergency: bool  # code rules matched: the website reminds staff to call the guardhouse / lift rescue now


@router.post("", status_code=201)
def log_complaint(body: LogIn, background: BackgroundTasks, user: CurrentUser = Depends(staff_only),
                  property_id: int = Depends(current_property)) -> LoggedOut:
    """Staff type in a complaint that came by phone, at the counter or from the guardhouse.

    It gets a ticket number and goes through the same AI workflow and code rules as a Telegram complaint.
    It is not linked to any Telegram account (the caller's identity is not checked), so the bot never
    messages anyone about it: staff call the person back.
    """
    detail = {"phone": "Phone call", "walk_in": "At the office counter", "guardhouse": "From the guardhouse"}
    with get_engine().begin() as conn:  # saved (committed) before the AI runs, as for Telegram complaints (FR-16)
        unit_id = None
        if body.unit:
            unit_id = conn.execute(text("SELECT id FROM units WHERE unit_no = :u AND property_id = :p"),
                                   {"u": body.unit, "p": property_id}).scalar()  # FR-44: in this property
            if unit_id is None:
                raise HTTPException(status_code=422, detail="There is no unit with that number.")
        complaint_id = conn.execute(
            text("INSERT INTO complaints (unit_id, source, logged_by, text, property_id) "
                 "VALUES (:u, :s, :by, :t, :p) RETURNING id"),
            {"u": unit_id, "s": body.source, "by": user.id, "t": body.text, "p": property_id},
        ).scalar_one()
        _record(conn, complaint_id, user, "created", f"Logged by staff: {detail[body.source]}")
    # The AI runs after the answer, so the staff member is not kept waiting (about 5 seconds).
    background.add_task(process_complaint, complaint_id, body.text, True)
    return LoggedOut(id=complaint_id, ticket=ticket_no(complaint_id), emergency=bool(find_emergencies(body.text)))


def _load(conn: Connection, complaint_id: int) -> Any:
    row = conn.execute(
        text(
            "SELECT c.*, u.unit_no, u.block, r.telegram_chat_id, s.email AS logged_by_email FROM complaints c "
            "LEFT JOIN residents r ON r.id = c.resident_id LEFT JOIN units u ON u.id = COALESCE(r.unit_id, c.unit_id) "
            "LEFT JOIN staff_users s ON s.id = c.logged_by WHERE c.id = :c"
        ),
        {"c": complaint_id},
    ).mappings().first()
    if row is None:
        raise HTTPException(status_code=404, detail="Ticket not found.")
    return row


@router.get("/{complaint_id}")
def get_complaint(
    complaint_id: int, conn: Connection = Depends(get_db), user: CurrentUser = Depends(staff_only)
) -> dict[str, Any]:
    """One ticket: the complaint, the AI result, why it took this route, the draft, jobs and the timeline."""
    row = _load(conn, complaint_id)
    events = conn.execute(
        text(
            "SELECT e.created_at, e.actor_type, e.event, e.detail, s.email AS staff_email, cc.name AS company "
            "FROM complaint_events e "
            "LEFT JOIN staff_users s ON e.actor_type IN ('staff', 'contractor') AND s.id = e.actor_id "
            "LEFT JOIN contractor_companies cc ON cc.id = s.company_id "
            "WHERE e.complaint_id = :c ORDER BY e.id"
        ),
        {"c": complaint_id},
    ).all()
    jobs = conn.execute(
        text(
            "SELECT j.id, j.status, j.contractor_note, j.updated_at, j.photo_path IS NOT NULL AS has_photo, "
            "cc.name AS company, cc.trade "
            "FROM jobs j JOIN contractor_companies cc ON cc.id = j.company_id WHERE j.complaint_id = :c ORDER BY j.id"
        ),
        {"c": complaint_id},
    ).mappings().all()
    also = conn.execute(
        text(
            "SELECT l.id, l.text, l.text_en, l.created_at, l.source, u.unit_no FROM complaints l "
            "LEFT JOIN residents r ON r.id = l.resident_id LEFT JOIN units u ON u.id = COALESCE(r.unit_id, l.unit_id) "
            "WHERE l.same_as = :c AND l.status = 'linked' ORDER BY l.id"
        ),
        {"c": complaint_id},
    ).all()
    audit(conn, user.role, user.id, "view_complaint", f"complaint:{complaint_id}")
    now = _now()
    return {
        "id": row["id"],
        "ticket": ticket_no(row["id"]),
        "text": row["text"],
        "text_en": row["text_en"],  # FR-51: English for staff when the resident wrote Mandarin or Tamil
        "language": row["language"],
        "input_kind": row["input_kind"],  # text, voice or video (FR-50/52)
        "unit": row["unit_no"],
        "block": row["block"],
        "has_photo": row["photo_path"] is not None,
        "has_media": row["media_path"] is not None,  # FR-52: the voice note or video, to play
        "source": row["source"],
        "logged_by": row["logged_by_email"],
        "can_message": row["telegram_chat_id"] is not None,  # staff-logged tickets: call the person back
        "created_at": row["created_at"],
        "due_at": None if row["status"] in DONE_STATUSES else due_time(row["created_at"], row["urgency"],
                                                                         row["sla_due_at"]),
        "overdue": is_overdue(row["created_at"], row["urgency"], row["status"], now, row["sla_due_at"]),
        "closed_at": row["closed_at"],
        "status": row["status"],
        "owner_id": row["owner_id"],  # FR-37
        "escalated_at": row["escalated_at"],
        "feedback": row["feedback"],  # FR-33
        "feedback_at": row["feedback_at"],
        "reopened": row["reopened_count"],
        # FR-30: a report joined to another ticket points to it; a main ticket lists the joined reports.
        "same_as": ({"id": row["same_as"], "ticket": ticket_no(row["same_as"])}
                    if row["status"] == "linked" and row["same_as"] else None),
        "also_reported": [
            {"id": a.id, "ticket": ticket_no(a.id), "unit": a.unit_no, "source": a.source, "created_at": a.created_at,
             "text": a.text, "text_en": a.text_en}
            for a in also
        ],
        "ai": {
            "type": row["complaint_type"],
            "urgency": row["urgency"],
            "location": row["location"],
            "request_type": row["request_type"],
            "suggested_route": row["suggested_route"],
            "reason": row["ai_reason"],
            "emergency_rules": row["emergency_rules"] or [],
        },
        "route": row["route"],
        "route_reasons": row["route_reasons"] or [],
        "rule_quoted": row["rule_quoted"],
        "draft_reply": row["draft_reply"],
        "job_note": row["job_note"],
        "jobs": [dict(job) for job in jobs],
        "timeline": [
            {
                "at": e.created_at,
                "event": e.event,
                "detail": e.detail,
                "by": e.company or e.staff_email or {"resident": "Resident", "ai": "AI", "system": "System"}.get(
                    e.actor_type, e.actor_type),
            }
            for e in events
        ],
    }


@router.get("/{complaint_id}/photo")
def get_photo(
    complaint_id: int, conn: Connection = Depends(get_db), user: CurrentUser = Depends(staff_only)
) -> FileResponse:
    """The resident's photo, only behind the staff login (photos are never public files)."""
    photo = conn.execute(text("SELECT photo_path FROM complaints WHERE id = :c"), {"c": complaint_id}).scalar()
    path = UPLOAD_DIR / Path(photo or "").name  # only the plain file name: no "../" tricks
    if not photo or not path.is_file():
        raise HTTPException(status_code=404, detail="No photo for this ticket.")
    audit(conn, user.role, user.id, "view_photo", f"complaint:{complaint_id}")
    media = "image/png" if path.suffix == ".png" else "image/jpeg"
    return FileResponse(path, media_type=media, headers={"Cache-Control": "private, no-store"})


@router.get("/{complaint_id}/media")
def get_media(
    complaint_id: int, conn: Connection = Depends(get_db), user: CurrentUser = Depends(staff_only)
) -> FileResponse:
    """FR-52: the resident's voice note or video, only behind the staff login (like photos)."""
    media = conn.execute(text("SELECT media_path FROM complaints WHERE id = :c"), {"c": complaint_id}).scalar()
    path = UPLOAD_DIR / Path(media or "").name  # only the plain file name: no "../" tricks
    if not media or not path.is_file():
        raise HTTPException(status_code=404, detail="No voice note or video for this ticket.")
    audit(conn, user.role, user.id, "view_media", f"complaint:{complaint_id}")
    kind = MEDIA_TYPES.get(path.suffix.lstrip("."), "application/octet-stream")
    return FileResponse(path, media_type=kind, headers={"Cache-Control": "private, no-store"})


class TextIn(BaseModel):
    text: str = Field(min_length=1, max_length=1000)

    @field_validator("text")
    @classmethod
    def not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Write a message.")
        return value


class CloseIn(BaseModel):
    note: str | None = Field(default=None, max_length=1000, description="Optional message for the resident")


class SentOut(BaseModel):
    ticket: str
    status: str
    sent_to_resident: bool


class SharedOut(SentOut):
    others_told: int  # residents whose reports of the same problem were joined to this ticket (FR-30)


async def _tell_others(chat_ids: list[int], message: str, ticket: str) -> int:
    """FR-30: the same update for every resident whose report was joined to this ticket."""
    return sum([await _tell_resident(chat_id, message, ticket) for chat_id in chat_ids])


JOINED = "This report is joined to {main}: work on that ticket, or unlink this report first."


async def _tell_resident(chat_id: int | None, message: str, ticket: str) -> bool:
    """Sends a bot message. The action is already saved, so a Telegram error only means "not delivered".
    A ticket that staff logged (phone, counter) has no chat: nothing is sent and staff call the person back."""
    if chat_id is None:
        return False
    try:
        await send_message(chat_id, await for_resident(chat_id, message))  # FR-51: + Mandarin/Tamil copy
        return True
    except httpx.HTTPError as error:
        logger.warning("Message for %s not sent: %s", ticket, type(error).__name__)
        return False


def _record(conn: Connection, complaint_id: int, user: CurrentUser, event: str, detail: str | None) -> None:
    conn.execute(
        text("INSERT INTO complaint_events (complaint_id, actor_type, actor_id, event, detail) "
             "VALUES (:c, 'staff', :u, :e, :d)"),
        {"c": complaint_id, "u": user.id, "e": event, "d": detail},
    )
    audit(conn, user.role, user.id, event, f"complaint:{complaint_id}")


def _save_message(complaint_id: int, user: CurrentUser, message: str) -> tuple[int | None, list[int], str]:
    with get_engine().begin() as conn:
        row = _load(conn, complaint_id)
        if row["status"] in ("closed", "rejected"):
            raise HTTPException(status_code=409, detail="This ticket is closed.")
        if row["status"] == "waiting_approval":
            raise HTTPException(status_code=409, detail="Approve or reject this ticket instead.")
        others = linked_chats(conn, complaint_id)
        if row["telegram_chat_id"] is None and not others:
            raise HTTPException(status_code=409, detail="This ticket was logged by staff, so there is no Telegram "
                                                        "chat. Call the person back instead.")
        _record(conn, complaint_id, user, "staff_reply", message[:200])
        return row["telegram_chat_id"], others, row["status"]


@router.post("/{complaint_id}/message")
async def message_resident(complaint_id: int, body: TextIn, user: CurrentUser = Depends(staff_only)) -> SharedOut:
    """Staff write to the resident through the bot (for example a rule question the house rules do not answer).
    On a ticket with joined reports, every resident who reported the problem gets it (FR-30)."""
    chat_id, others, status = await run_in_threadpool(_save_message, complaint_id, user, body.text)
    ticket = ticket_no(complaint_id)
    message = MESSAGES["decision"].format(ticket=ticket, reply=body.text)
    sent = await _tell_resident(chat_id, message, ticket)
    return SharedOut(ticket=ticket, status=status, sent_to_resident=sent,
                     others_told=await _tell_others(others, message, ticket))


@dataclass(frozen=True)
class Closed:
    chat_id: int | None
    others: list[int]
    contractor_emails: list[tuple[str, bool]]  # (address, the work was done) for every job still on the ticket


def _close(complaint_id: int, user: CurrentUser, note: str | None) -> Closed:
    with get_engine().begin() as conn:
        row = conn.execute(
            text("SELECT c.status, c.same_as, r.telegram_chat_id FROM complaints c "
                 "LEFT JOIN residents r ON r.id = c.resident_id WHERE c.id = :c FOR UPDATE OF c"),
            {"c": complaint_id},
        ).first()
        if row is None:
            raise HTTPException(status_code=404, detail="Ticket not found.")
        if row.status in ("closed", "rejected"):
            raise HTTPException(status_code=409, detail="This ticket is already closed.")
        if row.status == "waiting_approval":
            raise HTTPException(status_code=409, detail="Approve or reject this ticket first.")
        if row.status == "linked":
            raise HTTPException(status_code=409, detail=JOINED.format(main=ticket_no(row.same_as)))
        others = linked_chats(conn, complaint_id)  # read before the joined reports are closed below
        jobs = conn.execute(  # FR-32: the contractor hears that the job is closed ("thank you") or cancelled
            text("SELECT company_id, status FROM jobs WHERE complaint_id = :c AND status NOT IN ('verified', 'cancelled')"),
            {"c": complaint_id},
        ).all()
        emails = [(address, job.status == "done") for job in jobs
                  for address in contractor_addresses(conn, job.company_id)]
        conn.execute(
            # FR-33: the resident is asked "is it fixed?" (staff-logged tickets have no resident to ask)
            text("UPDATE complaints SET status = 'closed', closed_at = now(), sla_due_at = NULL, feedback = NULL, "
                 "feedback_at = NULL, feedback_asked_at = CASE WHEN resident_id IS NULL THEN NULL ELSE now() END "
                 "WHERE id = :c"),
            {"c": complaint_id},
        )
        joined = conn.execute(  # FR-30: the joined reports close with their main ticket
            text("UPDATE complaints SET status = 'closed', closed_at = now(), feedback = NULL, feedback_at = NULL, "
                 "feedback_asked_at = now() WHERE same_as = :c AND status = 'linked' RETURNING id"),
            {"c": complaint_id},
        ).scalars().all()
        for report in joined:
            conn.execute(
                text("INSERT INTO complaint_events (complaint_id, actor_type, actor_id, event, detail) "
                     "VALUES (:r, 'staff', :u, 'closed', :d)"),
                {"r": report, "u": user.id, "d": f"Closed with {ticket_no(complaint_id)}"},
            )
        conn.execute(  # done work is checked; unfinished work is cancelled, so a reopened ticket can get a new job
            text("UPDATE jobs SET status = CASE WHEN status = 'done' THEN 'verified' ELSE 'cancelled' END, "
                 "updated_at = now() WHERE complaint_id = :c AND status NOT IN ('verified', 'cancelled')"),
            {"c": complaint_id},
        )
        _record(conn, complaint_id, user, "closed", note)
        return Closed(row.telegram_chat_id, others, emails)


@router.post("/{complaint_id}/close")
async def close(complaint_id: int, background: BackgroundTasks, body: CloseIn | None = None,
                user: CurrentUser = Depends(staff_only)) -> SharedOut:
    """Close a ticket after checking the work. The bot tells the resident (with the note, if any), and the
    contractor gets "closed, thank you" (work done) or "cancelled" (work not done) by email.
    The body is optional: no body, or {"note": "..."}."""
    note = ((body.note if body else None) or "").strip() or None
    closed = await run_in_threadpool(_close, complaint_id, user, note)
    ticket = ticket_no(complaint_id)
    message = MESSAGES["closed"].format(ticket=ticket) + (f"\n\n{note}" if note else "") + \
        "\n\n" + MESSAGES["ask_feedback"]
    sent = await _tell_resident(closed.chat_id, message, ticket)
    for address, finished in closed.contractor_emails:
        background.add_task(send_quietly, send_job_closed_email, address, ticket=ticket, finished=finished)
    return SharedOut(ticket=ticket, status="closed", sent_to_resident=sent,
                     others_told=await _tell_others(closed.others, message, ticket))


class DecisionIn(BaseModel):
    approve: bool
    reply: str = Field(min_length=1, max_length=1000, description="The text the resident will receive")

    @field_validator("reply")
    @classmethod
    def not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Write a reply for the resident.")
        return value


@router.post("/{complaint_id}/decision")
async def decide_complaint(complaint_id: int, body: DecisionIn, user: CurrentUser = Depends(staff_only)) -> SentOut:
    """Approve or reject a ticket that waits for approval. Resumes the paused AI workflow, then tells the resident."""
    try:
        result = await run_in_threadpool(decide, complaint_id, user.id, body.approve, body.reply)
    except DecisionError as error:
        raise HTTPException(status_code=error.status_code, detail=str(error)) from None
    ticket = ticket_no(complaint_id)
    sent = await _tell_resident(result.chat_id, MESSAGES["decision"].format(ticket=ticket, reply=result.reply), ticket)
    return SentOut(ticket=ticket, status=result.status, sent_to_resident=sent)


# ---- JMB panel contractors (docs/WORKFLOWS.md 4.1) ----

# Which panel trade normally fixes each complaint type. Staff can still pick any active company.
TRADE_FOR_TYPE = {"plumbing": "plumbing", "electrical": "electrical", "lift": "lift",
                  "cleanliness": "cleaning", "security": "security"}
ACTIVE_JOB_STATUSES = ("assigned", "accepted", "in_progress")
# FR-45: a company may get a job only when it is active, contracted for the ticket's property (:p) and its contract
# has started and not ended (Malaysia date). Fixed SQL, values as parameters.
CONTRACTED = ("c.active AND EXISTS (SELECT 1 FROM company_properties cp WHERE cp.company_id = c.id AND cp.property_id = :p) "
              "AND (c.contract_start IS NULL OR c.contract_start <= (now() AT TIME ZONE 'Asia/Kuala_Lumpur')::date) "
              "AND (c.contract_end IS NULL OR c.contract_end >= (now() AT TIME ZONE 'Asia/Kuala_Lumpur')::date)")
# A contractor can only be sent to tickets that are still being handled by the office.
CANNOT_ASSIGN = {"closed": "This ticket is closed.", "rejected": "This ticket is closed.",
                 "auto_replied": "This ticket was answered automatically.",
                 "waiting_approval": "Approve or reject this ticket first."}


@router.get("/{complaint_id}/companies")
def panel_companies(complaint_id: int, conn: Connection = Depends(get_db)) -> list[dict[str, Any]]:
    """Active JMB panel companies, the ones for this ticket's trade first."""
    row = _load(conn, complaint_id)
    trade = TRADE_FOR_TYPE.get(row["complaint_type"] or "", "general")
    companies = conn.execute(  # FR-45: contracted for this property, contract running today
        text("SELECT id, name, trade FROM contractor_companies c WHERE " + CONTRACTED
             + " ORDER BY (trade = :t) DESC, name"),
        {"t": trade, "p": row["property_id"]},
    ).mappings().all()
    return [{**company, "suggested": company["trade"] == trade} for company in companies]


@dataclass(frozen=True)
class Assigned:
    chat_id: int | None
    others: list[int]  # chats of residents whose reports were joined to this ticket (FR-30)
    company: str
    emails: list[str]  # the company's verified contractor logins that mail can reach
    job_email: dict[str, str]  # what the new-job email says (no resident details)


class AssignedOut(SharedOut):
    contractor_emails: int  # how many contractor logins are emailed about the new job (0: phone the company)


def _email_contractor(to: str, job: dict[str, str]) -> None:
    """Runs after the answer. The job is already saved and on the contractor's page, so a mail error only logs."""
    try:
        send_new_job_email(to, **job)
    except Exception as error:  # noqa: BLE001 - SMTP down, wrong settings: never undo the assignment
        logger.warning("New-job email for %s not sent: %s", job["ticket"], type(error).__name__)


class AssignIn(BaseModel):
    company_id: int
    note: str | None = Field(default=None, max_length=500, description="Job note for the contractor (optional)")


def _assign(complaint_id: int, user: CurrentUser, body: AssignIn) -> Assigned:
    with get_engine().begin() as conn:
        row = conn.execute(
            text("SELECT c.status, c.same_as, c.location, c.complaint_type, c.urgency, c.created_at, c.sla_due_at, "
                 "c.property_id, "
                 "r.telegram_chat_id, "
                 "u.unit_no, u.block FROM complaints c LEFT JOIN residents r ON r.id = c.resident_id "
                 "LEFT JOIN units u ON u.id = COALESCE(r.unit_id, c.unit_id) WHERE c.id = :c FOR UPDATE OF c"),
            {"c": complaint_id},
        ).first()
        if row is None:
            raise HTTPException(status_code=404, detail="Ticket not found.")
        if row.status == "linked":
            raise HTTPException(status_code=409, detail=JOINED.format(main=ticket_no(row.same_as)))
        if row.status in CANNOT_ASSIGN:
            raise HTTPException(status_code=409, detail=CANNOT_ASSIGN[row.status])
        if row.location == "own_unit":
            # Inside a unit is the owner's job, with their own contractor (Rule 7.1, WORKFLOWS.md 4.2).
            raise HTTPException(status_code=409, detail="Work inside a unit is the owner's job, not the JMB panel's.")
        busy = conn.execute(
            text("SELECT count(*) FROM jobs WHERE complaint_id = :c AND status = ANY(:a)"),
            {"c": complaint_id, "a": list(ACTIVE_JOB_STATUSES)},
        ).scalar_one()
        if busy:
            raise HTTPException(status_code=409, detail="A contractor is already working on this ticket.")
        complaint_property = row.property_id
        company = conn.execute(
            text("SELECT name FROM contractor_companies c WHERE id = :id AND " + CONTRACTED),
            {"id": body.company_id, "p": complaint_property},
        ).scalar()
        if company is None:
            raise HTTPException(status_code=422, detail="Pick a company contracted for this property (Contractors page).")
        conn.execute(
            text("INSERT INTO jobs (complaint_id, company_id, assigned_by) VALUES (:c, :co, :u)"),
            {"c": complaint_id, "co": body.company_id, "u": user.id},
        )
        note = (body.note or "").strip()
        conn.execute(
            text("UPDATE complaints SET status = 'assigned', job_note = COALESCE(:n, job_note) WHERE id = :c"),
            {"c": complaint_id, "n": note or None},
        )
        _record(conn, complaint_id, user, "assigned", company)
        due = due_time(row.created_at, row.urgency, row.sla_due_at).astimezone(MALAYSIA_TIME)
        job_email = {"ticket": ticket_no(complaint_id), "job_type": row.complaint_type or "not sorted",
                     "urgency": row.urgency or "normal", "where": where_text(row.unit_no, row.block, row.location),
                     "due": f"{due:%d %b %Y, %I:%M %p} (Malaysia time)"}
        return Assigned(row.telegram_chat_id, linked_chats(conn, complaint_id), company,
                        contractor_addresses(conn, body.company_id), job_email)


@router.post("/{complaint_id}/assign")
async def assign(complaint_id: int, body: AssignIn, background: BackgroundTasks,
                 user: CurrentUser = Depends(staff_only)) -> AssignedOut:
    """Send a JMB panel company to a common-area problem. The bot tells the resident who is coming, and the
    company's contractor logins get an email, so they know about the job without watching the website."""
    result = await run_in_threadpool(_assign, complaint_id, user, body)
    ticket = ticket_no(complaint_id)
    message = MESSAGES["assigned"].format(ticket=ticket, company=result.company)
    sent = await _tell_resident(result.chat_id, message, ticket)
    others_told = await _tell_others(result.others, message, ticket)
    for email in result.emails:
        background.add_task(_email_contractor, email, result.job_email)
    return AssignedOut(ticket=ticket, status="assigned", sent_to_resident=sent, others_told=others_told,
                       contractor_emails=len(result.emails))


# ---- Many residents, one problem (FR-30) ----

def _unlink(report_id: int, user: CurrentUser) -> tuple[int | None, int]:
    with get_engine().begin() as conn:
        row = conn.execute(
            text("SELECT c.status, c.same_as, r.telegram_chat_id FROM complaints c "
                 "LEFT JOIN residents r ON r.id = c.resident_id WHERE c.id = :c FOR UPDATE OF c"),
            {"c": report_id},
        ).first()
        if row is None:
            raise HTTPException(status_code=404, detail="Ticket not found.")
        if row.status != "linked":
            raise HTTPException(status_code=409, detail="This report is not joined to another ticket.")
        conn.execute(text("UPDATE complaints SET status = 'open', same_as = NULL WHERE id = :c"), {"c": report_id})
        _record(conn, report_id, user, "unlinked", f"Not the same problem as {ticket_no(row.same_as)}")
        _record(conn, row.same_as, user, "report_unlinked", f"{ticket_no(report_id)} is a different problem")
        return row.telegram_chat_id, row.same_as


@router.post("/{complaint_id}/unlink")
async def unlink(complaint_id: int, user: CurrentUser = Depends(staff_only)) -> SentOut:
    """The AI joined a report to the wrong ticket: it becomes a ticket of its own again (a person corrects the AI).
    The resident is told, because they were told it had joined the other ticket."""
    chat_id, _main = await run_in_threadpool(_unlink, complaint_id, user)
    ticket = ticket_no(complaint_id)
    sent = await _tell_resident(chat_id, MESSAGES["unlinked"].format(ticket=ticket), ticket)
    return SentOut(ticket=ticket, status="open", sent_to_resident=sent)


@router.get("/{complaint_id}/jobs/{job_id}/photo")
def job_photo(
    complaint_id: int, job_id: int, conn: Connection = Depends(get_db), user: CurrentUser = Depends(staff_only)
) -> FileResponse:
    """The contractor's "work done" photo, for staff checking the work before closing."""
    photo = conn.execute(
        text("SELECT photo_path FROM jobs WHERE id = :j AND complaint_id = :c"), {"j": job_id, "c": complaint_id}
    ).scalar()
    path = UPLOAD_DIR / Path(photo or "").name
    if not photo or not path.is_file():
        raise HTTPException(status_code=404, detail="No photo for this job.")
    audit(conn, user.role, user.id, "view_job_photo", f"job:{job_id}")
    media = "image/png" if path.suffix == ".png" else "image/jpeg"
    return FileResponse(path, media_type=media, headers={"Cache-Control": "private, no-store"})
