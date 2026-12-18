"""Private renovation applications from /renovate (FR-26, FR-27). Design: docs/WORKFLOWS.md, section 4.2.

The owner's own contractor gets no login: the JMB only gives a permit, checks the house rules and records the deposit.
Steps: waiting_approval -> approved (permit number) or rejected; approved -> completed (common areas inspected)
-> deposit_refunded. The deposit is paid at the office: HuniOne only records "paid: yes/no" (no payments here).
Resident text is returned as plain text; the website shows it with {{ }} only (never v-html).
"""

import logging
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import Connection, text

from app.ai.renovation_summary import summarise
from app.audit import audit
from app.bot.handlers import MESSAGES, renovation_no
from app.bot.resident_language import for_resident
from app.bot.telegram_api import send_message
from app.db import get_db, get_engine
from app.paging import PageArg, SizeArg, answer, window
from app.properties import access_by, current_property
from app.deps import CurrentUser, require_roles

logger = logging.getLogger(__name__)
MALAYSIA_TIME = timezone(timedelta(hours=8))

staff_only = require_roles("staff", "admin")
# Every route in this file is for staff and admins only (checked on the server, NFR-01).
router = APIRouter(prefix="/renovations", tags=["renovations"], dependencies=[
    Depends(staff_only),
    # FR-44: an application of another property looks like it does not exist
    Depends(access_by("application_id", "SELECT u.property_id FROM renovation_applications a "
                                        "JOIN units u ON u.id = a.unit_id WHERE a.id = :i")),
])

Status = Literal["waiting_approval", "approved", "rejected", "completed", "deposit_refunded"]
# RN-000008 (application), PMT-000008 (permit) or just 8
_NUMBER = re.compile(r"^\s*(?:RN|PMT)?-?0*(\d{1,9})\s*$", re.IGNORECASE)
# Work on site may happen while the permit is "approved" (the table also allows "in_progress").
WORKING = ("approved", "in_progress")

_LIST_SQL = """
SELECT a.id, a.work_description, a.contractor_company, a.workers, a.start_date, a.end_date, a.code_problems,
       a.ai_summary, a.status, a.permit_no, a.deposit_paid, a.created_at, u.unit_no, u.block, s.email AS reviewed_by,
       count(*) OVER () AS total_count
FROM renovation_applications a
JOIN units u ON u.id = a.unit_id
LEFT JOIN staff_users s ON s.id = a.reviewed_by
WHERE {where}
ORDER BY (a.status = 'waiting_approval') DESC, a.start_date, a.id
LIMIT :limit OFFSET :offset
"""
RENOVATIONS_LIMIT = 200


def permit_no(application_id: int) -> str:
    return f"PMT-{application_id:06d}"


def today() -> date:
    return datetime.now(MALAYSIA_TIME).date()


def _row(r: Any) -> dict[str, Any]:
    return {
        "id": r["id"],
        "number": renovation_no(r["id"]),
        "unit": r["unit_no"],
        "block": r["block"],
        "work": r["work_description"],
        "contractor": r["contractor_company"],
        "workers": r["workers"],
        "start_date": r["start_date"],
        "end_date": r["end_date"],
        "days": (r["end_date"] - r["start_date"]).days + 1,
        "code_problems": r["code_problems"] or [],
        "ai_summary": r["ai_summary"],
        "status": r["status"],
        "permit_no": r["permit_no"],
        "deposit_paid": r["deposit_paid"],
        "created_at": r["created_at"],
        "reviewed_by": r["reviewed_by"],
    }


@router.get("")
def list_applications(
    status: Status | None = None,
    q: str | None = Query(default=None, max_length=50, description="RN-000008, PMT-000008 or a unit like A-12-03"),
    page: int | None = PageArg,
    page_size: int = SizeArg,
    conn: Connection = Depends(get_db),
    user: CurrentUser = Depends(staff_only),
    property_id: int = Depends(current_property),
) -> Any:
    """Applications waiting for approval first, then by start date. The owner's details are viewed: audited."""
    where, params = ["u.property_id = :property"], {**window(page, page_size, RENOVATIONS_LIMIT), "property": property_id}
    if status:
        where.append("a.status = :status")
        params["status"] = status
    if q and q.strip():
        number = _NUMBER.match(q)
        if number:
            where.append("a.id = :id")
            params["id"] = int(number.group(1))
        else:
            where.append("upper(u.unit_no) = upper(:unit)")
            params["unit"] = q.strip()
    sql = _LIST_SQL.format(where=" AND ".join(where))
    rows = conn.execute(text(sql), params).mappings().all()
    audit(conn, user.role, user.id, "view_renovations")
    return answer(conn, sql, params, rows, [_row(r) for r in rows], page, page_size)


@router.get("/permit/{number}")
def check_permit(number: str, conn: Connection = Depends(get_db), user: CurrentUser = Depends(staff_only),
                 property_id: int = Depends(current_property)) -> dict:
    """Guardhouse check (Rule 1.4): may this contractor work today? Only approved permits can be found."""
    found = re.match(r"^\s*(?:PMT)?-?0*(\d{1,9})\s*$", number, re.IGNORECASE)
    row = None
    if found:
        row = conn.execute(
            text(_LIST_SQL.format(where="a.permit_no = :p AND u.property_id = :property")),  # FR-44
            {"p": permit_no(int(found.group(1))), "limit": 1, "offset": 0, "property": property_id},
        ).mappings().first()
    audit(conn, user.role, user.id, "check_permit", f"permit:{number[:20]}")
    if row is None:
        raise HTTPException(status_code=404, detail="No permit with this number.")
    day = today()
    if row["status"] not in WORKING:
        reason = "This permit is finished." if row["status"] in ("completed", "deposit_refunded") else "Not approved."
    elif day < row["start_date"]:
        reason = f"Work starts on {row['start_date']:%d/%m/%Y}."
    elif day > row["end_date"]:
        reason = f"The permit ended on {row['end_date']:%d/%m/%Y}."
    elif day.weekday() == 6:
        reason = "No renovation on Sundays (Rule 1.1)."
    else:
        reason = None
    hours = "9:00 am - 1:00 pm (Saturday)" if day.weekday() == 5 else "9:00 am - 5:00 pm"
    return {**_row(row), "valid_today": reason is None, "reason": reason or f"Allowed today, {hours} (Rule 1.1).",
            "work": None}  # the guard needs the unit, company and workers, not the owner's description


@router.post("/{application_id}/summary")
async def ai_summary(application_id: int) -> dict[str, str | None]:
    """The AI summary for staff, written the first time staff open the application (FR-26)."""
    return {"ai_summary": await run_in_threadpool(summarise, application_id)}


class DecisionIn(BaseModel):
    approve: bool
    reason: str | None = Field(default=None, max_length=1000, description="Needed to reject; sent to the owner")

    @field_validator("reason")
    @classmethod
    def strip(cls, value: str | None) -> str | None:
        return (value or "").strip() or None


class SentOut(BaseModel):
    number: str
    status: str
    permit_no: str | None = None
    sent_to_resident: bool


async def _tell(chat_id: int, message: str, number: str) -> bool:
    """The action is already saved, so a Telegram error only means "not delivered"."""
    try:
        await send_message(chat_id, await for_resident(chat_id, message))  # FR-51: + Mandarin/Tamil copy
        return True
    except httpx.HTTPError as error:
        logger.warning("Message for %s not sent: %s", number, type(error).__name__)
        return False


def _lock(conn: Connection, application_id: int) -> Any:
    row = conn.execute(
        text("SELECT a.*, r.telegram_chat_id FROM renovation_applications a JOIN residents r ON r.id = a.resident_id "
             "WHERE a.id = :id FOR UPDATE OF a"),
        {"id": application_id},
    ).mappings().first()
    if row is None:
        raise HTTPException(status_code=404, detail="Application not found.")
    return row


def _decide(application_id: int, user: CurrentUser, body: DecisionIn) -> tuple[int, str | None]:
    with get_engine().begin() as conn:
        row = _lock(conn, application_id)
        if row["status"] != "waiting_approval":
            raise HTTPException(status_code=409, detail="This application was already decided.")
        if body.approve and row["end_date"] < today():
            raise HTTPException(status_code=409, detail="The dates have passed. Ask the owner to apply again.")
        permit = permit_no(application_id) if body.approve else None
        conn.execute(
            text("UPDATE renovation_applications SET status = :s, permit_no = :p, reviewed_by = :u WHERE id = :id"),
            {"s": "approved" if body.approve else "rejected", "p": permit, "u": user.id, "id": application_id},
        )
        audit(conn, user.role, user.id, "renovation_approved" if body.approve else "renovation_rejected",
              f"renovation:{application_id}")
        return row["telegram_chat_id"], permit


@router.post("/{application_id}/decision")
async def decide(application_id: int, body: DecisionIn, user: CurrentUser = Depends(staff_only)) -> SentOut:
    """Approve -> permit number sent by the bot with Rules 1.1, 1.3, 1.4 and 1.6. Reject -> the reason is sent."""
    if not body.approve and not body.reason:
        raise HTTPException(status_code=422, detail="Write the reason for the owner.")
    chat_id, permit = await run_in_threadpool(_decide, application_id, user, body)
    number = renovation_no(application_id)
    if body.approve:
        message = MESSAGES["renovate_approved"].format(number=number, permit=permit)
        if body.reason:
            message += f"\n\n{body.reason}"
    else:
        message = MESSAGES["renovate_rejected"].format(number=number, reason=body.reason)
    return SentOut(number=number, status="approved" if body.approve else "rejected", permit_no=permit,
                   sent_to_resident=await _tell(chat_id, message, number))


class DepositIn(BaseModel):
    paid: bool


def _deposit(application_id: int, user: CurrentUser, paid: bool) -> None:
    with get_engine().begin() as conn:
        row = _lock(conn, application_id)
        if row["status"] not in (*WORKING, "completed"):
            raise HTTPException(status_code=409, detail="The deposit is only recorded for approved permits.")
        conn.execute(text("UPDATE renovation_applications SET deposit_paid = :p WHERE id = :id"),
                     {"p": paid, "id": application_id})
        audit(conn, user.role, user.id, "deposit_paid" if paid else "deposit_not_paid", f"renovation:{application_id}")


@router.post("/{application_id}/deposit")
async def update_deposit(application_id: int, body: DepositIn, user: CurrentUser = Depends(staff_only)) -> dict:
    """Mark the RM 1,000 deposit paid at the office (Rule 1.3). No money moves through HuniOne."""
    await run_in_threadpool(_deposit, application_id, user, body.paid)
    return {"number": renovation_no(application_id), "deposit_paid": body.paid}


def _move(application_id: int, user: CurrentUser, step: str) -> int:
    with get_engine().begin() as conn:
        row = _lock(conn, application_id)
        if step == "completed" and row["status"] not in WORKING:
            raise HTTPException(status_code=409, detail="Only an approved permit can be marked inspected.")
        if step == "deposit_refunded":
            if row["status"] != "completed":
                raise HTTPException(status_code=409, detail="Inspect the common areas first.")
            if not row["deposit_paid"]:
                raise HTTPException(status_code=409, detail="No deposit was recorded as paid.")
        conn.execute(text("UPDATE renovation_applications SET status = :s WHERE id = :id"),
                     {"s": step, "id": application_id})
        audit(conn, user.role, user.id, f"renovation_{step}", f"renovation:{application_id}")
        return row["telegram_chat_id"]


@router.post("/{application_id}/complete")
async def complete(application_id: int, user: CurrentUser = Depends(staff_only)) -> SentOut:
    """The work is finished and staff checked the common areas are clean and undamaged (Rule 1.3)."""
    chat_id = await run_in_threadpool(_move, application_id, user, "completed")
    number = renovation_no(application_id)
    sent = await _tell(chat_id, MESSAGES["renovate_completed"].format(number=number), number)
    return SentOut(number=number, status="completed", sent_to_resident=sent)


@router.post("/{application_id}/refund")
async def refund(application_id: int, user: CurrentUser = Depends(staff_only)) -> SentOut:
    """Approve the deposit refund (the money itself is returned at the office)."""
    chat_id = await run_in_threadpool(_move, application_id, user, "deposit_refunded")
    number = renovation_no(application_id)
    sent = await _tell(chat_id, MESSAGES["renovate_refund"].format(number=number), number)
    return SentOut(number=number, status="deposit_refunded", sent_to_resident=sent)
