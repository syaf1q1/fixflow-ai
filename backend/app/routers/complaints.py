"""Staff ticket monitoring and decisions (FR-21 to FR-23). Design: docs/WORKFLOWS.md, sections 2-3."""

import logging

import httpx
from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, field_validator

from app.ai.workflow import DecisionError, decide
from app.bot.handlers import MESSAGES, ticket_no
from app.bot.telegram_api import send_message
from app.deps import CurrentUser, require_roles

logger = logging.getLogger(__name__)

# Every route in this file is for staff and admins only (checked on the server, NFR-01).
router = APIRouter(
    prefix="/complaints",
    tags=["complaints"],
    dependencies=[Depends(require_roles("staff", "admin"))],
)


@router.get("")
def list_complaints() -> None:
    # TODO (Day 4): staff only. Filters: route, status, urgency, type, block, company, q (ticket no).
    #   Order with app.sla.queue_sort_key: emergency first, then overdue, then due time.
    #   Every filter value is checked against an allow-list and passed as a SQL parameter.
    raise HTTPException(status_code=501, detail="Not built yet")


@router.get("/summary")
def summary() -> None:
    # TODO (Day 4): staff only. Counts: open, emergency, waiting_approval, overdue, auto_replied_today.
    raise HTTPException(status_code=501, detail="Not built yet")


@router.get("/{complaint_id}")
def get_complaint(complaint_id: int) -> None:
    # TODO (Day 4): staff only. Return the ticket, AI result, route + route_reasons, draft and the
    #   complaint_events timeline. Write an audit_log "view" row.
    raise HTTPException(status_code=501, detail="Not built yet")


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


class DecisionOut(BaseModel):
    ticket: str
    status: str
    sent_to_resident: bool


@router.post("/{complaint_id}/decision")
async def decide_complaint(
    complaint_id: int, body: DecisionIn, user: CurrentUser = Depends(require_roles("staff", "admin"))
) -> DecisionOut:
    """Approve or reject a ticket that waits for approval. Resumes the paused AI workflow, then tells the resident."""
    try:
        result = await run_in_threadpool(decide, complaint_id, user.id, body.approve, body.reply)
    except DecisionError as error:
        raise HTTPException(status_code=error.status_code, detail=str(error)) from None
    ticket = ticket_no(complaint_id)
    try:
        await send_message(result.chat_id, MESSAGES["decision"].format(ticket=ticket, reply=result.reply))
        sent = True
    except httpx.HTTPError as error:  # the decision is saved; staff can see it was not delivered
        logger.warning("Decision for %s saved but not sent: %s", ticket, type(error).__name__)
        sent = False
    return DecisionOut(ticket=ticket, status=result.status, sent_to_resident=sent)


@router.post("/{complaint_id}/assign")
def assign(complaint_id: int) -> None:
    # TODO (Day 4): staff only. Create a job for a JMB panel company (contractor_companies, active only).
    #   Common-area tickets only; own-unit work is the owner's own contractor (docs/WORKFLOWS.md 4.2).
    raise HTTPException(status_code=501, detail="Not built yet")


@router.post("/{complaint_id}/close")
def close(complaint_id: int) -> None:
    # TODO (Day 4): staff only. Close after checking the work; the bot tells the resident.
    raise HTTPException(status_code=501, detail="Not built yet")
