"""Staff and admin: scheduled preventive maintenance (FR-39, improvement guide item 8). See app/maintenance.py."""

from datetime import date, datetime, timezone
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, StringConstraints, field_validator
from sqlalchemy import Connection, text

from app.audit import audit
from app.db import get_db, get_engine
from app.deps import CurrentUser, require_roles
from app.maintenance import CATEGORY_LABELS, end_of, run_schedule, today
from app.properties import access_by, current_property

staff_only = require_roles("staff", "admin")
router = APIRouter(prefix="/maintenance", tags=["maintenance"], dependencies=[
    Depends(staff_only), Depends(access_by("asset_id", "SELECT property_id FROM assets WHERE id = :i"))])  # FR-44

Category = Literal["pool", "gym", "lift", "landscaping", "cleaning", "water_tank", "electrical", "other"]


class AssetIn(BaseModel):
    name: str = Field(min_length=3, max_length=120, description="e.g. Swimming pool maintenance")
    location: str = Field(min_length=2, max_length=120, description="e.g. Block A, level 5 pool deck")
    block: Annotated[str, StringConstraints(pattern=r"^[A-Z]$")] | None = None
    category: Category
    company_id: int
    checklist: str = Field(min_length=3, max_length=1500, description="One task per line")
    interval_days: int = Field(ge=1, le=366)
    next_due: date

    @field_validator("name", "location", "checklist")
    @classmethod
    def not_blank(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 2:
            raise ValueError("Fill this in.")
        return value


@router.get("/companies")
def companies(conn: Connection = Depends(get_db)) -> list[dict[str, Any]]:
    """The active JMB panel companies, for the asset form."""
    return [dict(r) for r in conn.execute(
        text("SELECT id, name, trade FROM contractor_companies WHERE active ORDER BY name")).mappings()]


@router.get("/assets")
def list_assets(conn: Connection = Depends(get_db), property_id: int = Depends(current_property)) -> list[dict[str, Any]]:
    """Every asset with its next service date and its latest visit."""
    rows = conn.execute(text(
        "SELECT a.id, a.name, a.location, a.block, a.category, a.checklist, a.interval_days, a.next_due, a.active, "
        "cc.name AS company, cc.id AS company_id, "
        "(SELECT count(*) FROM maintenance_visits v WHERE v.asset_id = a.id) AS visits, "
        "(SELECT v.due_date FROM maintenance_visits v WHERE v.asset_id = a.id ORDER BY v.due_date DESC LIMIT 1) AS last_due, "
        "(SELECT c.status FROM maintenance_visits v JOIN complaints c ON c.id = v.complaint_id "
        " WHERE v.asset_id = a.id ORDER BY v.due_date DESC LIMIT 1) AS last_status "
        "FROM assets a JOIN contractor_companies cc ON cc.id = a.company_id WHERE a.property_id = :p "
        "ORDER BY a.active DESC, a.next_due, a.id"), {"p": property_id},
    ).mappings().all()
    return [{**dict(r), "category_label": CATEGORY_LABELS[r["category"]]} for r in rows]


@router.post("/assets")
def add_asset(body: AssetIn, conn: Connection = Depends(get_db), user: CurrentUser = Depends(staff_only),
              property_id: int = Depends(current_property)) -> dict:
    if not conn.execute(text("SELECT active FROM contractor_companies WHERE id = :c"), {"c": body.company_id}).scalar():
        raise HTTPException(status_code=422, detail="Pick an active company from the JMB panel.")
    if body.next_due < today():
        raise HTTPException(status_code=422, detail="The first service date cannot be in the past.")
    asset_id = conn.execute(text(
        "INSERT INTO assets (name, location, block, category, company_id, checklist, interval_days, next_due, "
        "created_by, property_id) VALUES (:name, :location, :block, :category, :company_id, :checklist, "
        ":interval_days, :next_due, :u, :p) RETURNING id"), {**body.model_dump(), "u": user.id, "p": property_id}
    ).scalar_one()
    audit(conn, user.role, user.id, "add_asset", f"asset:{asset_id}")
    return {"id": asset_id}


class ActiveIn(BaseModel):
    active: bool


@router.post("/assets/{asset_id}/active")
def set_active(asset_id: int, body: ActiveIn, conn: Connection = Depends(get_db),
               user: CurrentUser = Depends(staff_only)) -> dict:
    """Pause or restart a schedule (for example while a facility is closed). History is kept."""
    found = conn.execute(text("UPDATE assets SET active = :a WHERE id = :i RETURNING id"),
                         {"a": body.active, "i": asset_id}).scalar()
    if found is None:
        raise HTTPException(status_code=404, detail="Asset not found.")
    audit(conn, user.role, user.id, "resume_asset" if body.active else "pause_asset", f"asset:{asset_id}")
    return {"id": asset_id, "active": body.active}


@router.get("/assets/{asset_id}/history")
def asset_history(asset_id: int, conn: Connection = Depends(get_db)) -> dict[str, Any]:
    """Every visit: date, ticket, status, the contractor's service note and photo, late or missed."""
    asset = conn.execute(text("SELECT id, name, location, next_due FROM assets WHERE id = :a"), {"a": asset_id}).first()
    if asset is None:
        raise HTTPException(status_code=404, detail="Asset not found.")
    rows = conn.execute(text(
        "SELECT v.due_date, c.id, c.status, c.closed_at, j.contractor_note, j.photo_path IS NOT NULL AS has_photo, "
        "j.status AS job_status, cc.name AS company FROM maintenance_visits v JOIN complaints c ON c.id = v.complaint_id "
        "LEFT JOIN jobs j ON j.complaint_id = c.id LEFT JOIN contractor_companies cc ON cc.id = j.company_id "
        "WHERE v.asset_id = :a ORDER BY v.due_date DESC, j.id DESC"), {"a": asset_id}).mappings().all()
    now = datetime.now(timezone.utc)
    visits, seen, newer_exists = [], set(), False
    for r in rows:
        if r["id"] in seen:
            continue
        seen.add(r["id"])
        due_end, done = end_of(r["due_date"]), r["status"] == "closed"
        missed = not done and newer_exists  # never closed, and the next visit already came
        late = (done and r["closed_at"] > due_end) or (not done and not missed and now > due_end)
        visits.append({"due_date": r["due_date"], "id": r["id"], "ticket": f"FF-{r['id']:06d}", "status": r["status"],
                       "job_status": r["job_status"], "company": r["company"], "closed_at": r["closed_at"],
                       "service_note": r["contractor_note"], "has_photo": r["has_photo"],
                       "late": late, "missed": missed})
        newer_exists = True
    return {"id": asset.id, "name": asset.name, "location": asset.location, "next_due": asset.next_due,
            "visits": visits}


@router.post("/run")
async def run_now(user: CurrentUser = Depends(staff_only)) -> dict[str, int]:
    """Makes the visits that are due today now (the backend also does this every 5 minutes)."""
    made = await run_in_threadpool(run_schedule)
    with get_engine().begin() as conn:
        audit(conn, user.role, user.id, "run_maintenance_schedule", None)
    return {"visits_made": made}
