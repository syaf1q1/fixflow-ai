"""Staff ticket monitoring and decisions (FR-21 to FR-23). Design: docs/WORKFLOWS.md, sections 2-3."""

from fastapi import APIRouter, Depends, HTTPException

from app.deps import require_roles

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


@router.post("/{complaint_id}/decision")
def decide(complaint_id: int) -> None:
    # TODO (Day 4): staff only. Body: approve or reject + (possibly edited) reply text.
    #   Only for status waiting_approval. Resume the LangGraph workflow, which sends the reply through the bot.
    #   Add a complaint_events row and an audit_log row.
    raise HTTPException(status_code=501, detail="Not built yet")


@router.post("/{complaint_id}/assign")
def assign(complaint_id: int) -> None:
    # TODO (Day 4): staff only. Create a job for a JMB panel company (contractor_companies, active only).
    #   Common-area tickets only; own-unit work is the owner's own contractor (docs/WORKFLOWS.md 4.2).
    raise HTTPException(status_code=501, detail="Not built yet")


@router.post("/{complaint_id}/close")
def close(complaint_id: int) -> None:
    # TODO (Day 4): staff only. Close after checking the work; the bot tells the resident.
    raise HTTPException(status_code=501, detail="Not built yet")
