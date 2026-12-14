"""JMB contractor jobs (FR-24). A contractor only ever sees their own company's jobs (NFR-01)."""

from fastapi import APIRouter, Depends, HTTPException

from app.deps import require_roles

# Every route in this file is for JMB contractors only (checked on the server, NFR-01).
router = APIRouter(
    prefix="/jobs",
    tags=["jobs"],
    dependencies=[Depends(require_roles("contractor"))],
)


@router.get("")
def my_jobs() -> None:
    # TODO (Day 4): contractor only. WHERE company_id = :current_user_company_id
    #   (taken from the login, never from the request). Return unit/area and job note only.
    raise HTTPException(status_code=501, detail="Not built yet")


@router.post("/{job_id}/status")
def update_status(job_id: int) -> None:
    # TODO (Day 4): check the job belongs to the current contractor's company; allowed steps only:
    #   assigned -> accepted -> in_progress -> done. Tell the resident through the bot.
    #   (Should have) a quote above the limit waits for approval before in_progress.
    raise HTTPException(status_code=501, detail="Not built yet")
