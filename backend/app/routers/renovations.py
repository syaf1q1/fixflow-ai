"""Private renovation applications from /renovate (FR-26, FR-27). Design: docs/WORKFLOWS.md, section 4.2."""

from fastapi import APIRouter, Depends, HTTPException

from app.deps import require_roles

# Every route in this file is for staff and admins only (checked on the server, NFR-01).
router = APIRouter(
    prefix="/renovations",
    tags=["renovations"],
    dependencies=[Depends(require_roles("staff", "admin"))],
)


@router.get("")
def list_applications() -> None:
    # TODO (Day 4): staff only. Filter by status; search by permit number (guardhouse check).
    raise HTTPException(status_code=501, detail="Not built yet")


@router.post("/{application_id}/decision")
def decide(application_id: int) -> None:
    # TODO (Day 4): staff only. Approve -> create a permit number and send it through the bot with the
    #   Rule 1.1 working hours and the Rule 1.3 deposit reminder. Reject -> send the reason.
    raise HTTPException(status_code=501, detail="Not built yet")


@router.post("/{application_id}/deposit")
def update_deposit(application_id: int) -> None:
    # TODO (Day 4): staff only. Mark the deposit paid / refunded (paid at the office; no payments here).
    raise HTTPException(status_code=501, detail="Not built yet")
