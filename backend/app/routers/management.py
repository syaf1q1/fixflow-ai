"""The management company ("manager", FR-45): one view of every property, and the contractor panel's contracts.

- GET /portfolio: every property side by side – open, emergency, overdue and escalated tickets, tickets closed in the
  last 30 days and how many on time, residents' "fixed" answers, this month's fees (billed, collected, outstanding),
  bookings waiting for a JMB, late maintenance visits and the people with access. Totals at the bottom.
- /contractors: the panel companies with their contract (start, end, note), the properties each one is contracted
  for, and their jobs in the last 90 days (finished, open, went overdue). Only a company contracted for a property, with
  a contract running today, can get a job there (app/routers/complaints.py, CONTRACTED).
Counts only, never resident details. Only managers; every view and change is audited.
"""

import csv
import io
from datetime import date, datetime, timedelta, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import Connection, text

from app.audit import audit
from app.db import get_db, get_engine
from app.deps import CurrentUser, require_roles
from app.routers.users import switch_off
from app.fees import invoice_rows, summary
from app.holidays import closed_on
from app.routers.stats import closing_times, percent
from app.sla import overdue_sql

manager_only = require_roles("manager")
router = APIRouter(tags=["management"], dependencies=[Depends(manager_only)])
MALAYSIA_TIME = timezone(timedelta(hours=8))
OPEN = "c.status NOT IN ('auto_replied', 'closed', 'rejected', 'linked')"
Trade = Literal["plumbing", "electrical", "lift", "cleaning", "security", "general", "landscaping", "pest_control",
                "civil", "gate"]
# Fixed SQL built once from fixed pieces (no user values; :p is a parameter).
_TICKET_COUNTS = (
    f"SELECT count(*) FILTER (WHERE {OPEN}) AS open, "
    f"count(*) FILTER (WHERE {OPEN} AND c.urgency = 'emergency') AS emergency, "
    f"count(*) FILTER (WHERE {overdue_sql()}) AS overdue, "
    f"count(*) FILTER (WHERE {OPEN} AND c.escalated_at IS NOT NULL) AS escalated "
    "FROM complaints c WHERE c.property_id = :p"
)


@router.get("/portfolio")
def portfolio(conn: Connection = Depends(get_db), user: CurrentUser = Depends(manager_only)) -> dict[str, Any]:
    today = datetime.now(MALAYSIA_TIME).date()
    month = today.replace(day=1)
    since = datetime.now(timezone.utc) - timedelta(days=30)
    rows = []
    for p in conn.execute(text("SELECT id, code, name, kind, active, address, latitude::float AS latitude, "
                               "longitude::float AS longitude, state, city, postcode FROM properties "
                               "WHERE archived_at IS NULL "
                               "ORDER BY id")).mappings():
        pid = p["id"]
        tickets = conn.execute(text(_TICKET_COUNTS), {"p": pid}).one()
        closed = conn.execute(text(
            "SELECT created_at, closed_at, urgency FROM complaints WHERE property_id = :p AND status = 'closed' "
            "AND same_as IS NULL AND closed_at >= :s"), {"p": pid, "s": since}).all()
        times = closing_times([(r.created_at, r.closed_at, r.urgency) for r in closed])
        closed_n, on_time = sum(t["closed"] for t in times), sum(t["on_time"] for t in times)
        answers = conn.execute(text(
            "SELECT count(*) FILTER (WHERE e.event = 'feedback_fixed') AS fixed, count(*) AS answered "
            "FROM complaint_events e JOIN complaints c ON c.id = e.complaint_id WHERE c.property_id = :p "
            "AND e.event IN ('feedback_fixed', 'feedback_not_fixed') AND e.created_at >= :s"),
            {"p": pid, "s": since}).one()
        fees = summary(invoice_rows(conn, month, pid))
        extra = conn.execute(text(
            "SELECT (SELECT count(*) FROM units WHERE property_id = :p) AS units, "
            "(SELECT count(DISTINCT block) FROM units WHERE property_id = :p) AS blocks, "
            "(SELECT count(*) FROM bookings b JOIN facilities f ON f.id = b.facility_id WHERE f.property_id = :p "
            " AND b.status = 'requested' AND b.ends_at > now()) AS bookings_waiting, "
            "(SELECT count(*) FROM maintenance_visits v JOIN complaints c ON c.id = v.complaint_id "
            " JOIN assets a ON a.id = v.asset_id WHERE a.property_id = :p AND c.status <> 'closed' "
            " AND v.due_date < (now() AT TIME ZONE 'Asia/Kuala_Lumpur')::date) AS maintenance_late, "
            "(SELECT count(*) FROM property_access x JOIN staff_users s ON s.id = x.staff_id "
            " WHERE x.property_id = :p AND s.role = 'admin') AS jmb_admins, "
            "(SELECT count(*) FROM property_access x JOIN staff_users s ON s.id = x.staff_id "
            " WHERE x.property_id = :p AND s.role = 'staff') AS staff, "
            "(SELECT count(*) FROM company_properties cp WHERE cp.property_id = :p) AS contractors"),
            {"p": pid}).one()
        rows.append({**dict(p), "units": extra.units, "blocks": extra.blocks, "open": tickets.open, "emergency": tickets.emergency,
                     "overdue": tickets.overdue, "escalated": tickets.escalated, "closed_30d": closed_n,
                     "on_time_pct": percent(on_time, closed_n), "fixed_pct": percent(answers.fixed, answers.answered),
                     "fees_billed_rm": f"{fees['billed_rm']:.2f}", "fees_outstanding_rm": f"{fees['outstanding_rm']:.2f}",
                     "collection_rate": fees["collection_rate"], "bookings_waiting": extra.bookings_waiting,
                     "maintenance_late": extra.maintenance_late, "jmb_admins": extra.jmb_admins, "staff": extra.staff,
                     "contractors": extra.contractors})
        holiday = closed_on(conn, pid, today)  # FR-56: the office is closed today
        rows[-1].update(office_closed=holiday is not None, holiday_title=holiday["title"] if holiday else None,
                        reopens_on=holiday["reopens_on"] if holiday else None)
        rows[-1]["status"] = map_status(rows[-1])
    keys = ("units", "open", "emergency", "overdue", "escalated", "closed_30d", "bookings_waiting", "maintenance_late")
    totals = {k: sum(r[k] for r in rows) for k in keys}
    totals["properties"] = len(rows)
    totals["offices_closed"] = sum(1 for r in rows if r["office_closed"])
    totals["fees_outstanding_rm"] = f"{sum(float(r['fees_outstanding_rm']) for r in rows):.2f}"
    billed = sum(float(r["fees_billed_rm"]) for r in rows)
    totals["collection_rate"] = (round(100 * (billed - float(totals["fees_outstanding_rm"])) / billed)
                                 if billed else None)
    audit(conn, user.role, user.id, "view_portfolio", None)
    return {"month": f"{month:%Y-%m}", "properties": rows, "totals": totals}


def map_status(row: dict[str, Any]) -> str:
    """FR-55: the colour of the property's map marker. Red: an open emergency (even while the office is closed).
    Blue: the office is closed for a holiday (FR-56). Amber: overdue tickets or late maintenance. Green: nothing
    urgent. Grey: the property is switched off."""
    if not row["active"]:
        return "inactive"
    if row["emergency"]:
        return "emergency"
    if row.get("office_closed"):
        return "holiday"
    if row["overdue"] or row["maintenance_late"]:
        return "attention"
    return "ok"


CSV_COLUMNS = (("name", "Property"), ("kind", "Type"), ("state", "State"), ("city", "City"), ("units", "Units/houses"), ("open", "Open tickets"),
               ("emergency", "Emergency"), ("overdue", "Overdue"), ("escalated", "Escalated"),
               ("closed_30d", "Closed (30 days)"), ("on_time_pct", "On time %"), ("fixed_pct", "Resident satisfaction %"),
               ("fees_billed_rm", "Fees billed RM"), ("fees_outstanding_rm", "Fees outstanding RM"),
               ("collection_rate", "Collection rate %"), ("bookings_waiting", "Pending bookings"),
               ("maintenance_late", "Late maintenance"), ("jmb_admins", "JMB admins"), ("staff", "Staff"))


@router.get("/portfolio.csv")
def portfolio_csv(conn: Connection = Depends(get_db), user: CurrentUser = Depends(manager_only)) -> Response:
    """FR-55: the property comparison as a spreadsheet for the monthly management meeting."""
    data = portfolio(conn, user)
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow([label for _, label in CSV_COLUMNS])
    for row in data["properties"]:
        writer.writerow(["" if row.get(key) is None else row[key] for key, _ in CSV_COLUMNS])
    audit(conn, user.role, user.id, "export_portfolio", None)
    name = f"hunione-portfolio-{data['month']}.csv"
    return Response(content="\ufeff" + out.getvalue(), media_type="text/csv; charset=utf-8",  # BOM: Excel reads UTF-8
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ---- the contractor panel's contracts ----

def _company_rows(conn: Connection) -> list[dict[str, Any]]:
    today = datetime.now(MALAYSIA_TIME).date()
    rows = conn.execute(text(
        "SELECT c.id, c.name, c.trade, c.active, c.contract_start, c.contract_end, c.contract_note, "
        "(SELECT count(*) FROM staff_users s WHERE s.company_id = c.id AND s.role = 'contractor') AS logins, "
        "(SELECT coalesce(array_agg(cp.property_id ORDER BY cp.property_id), '{}') FROM company_properties cp "
        " WHERE cp.company_id = c.id) AS property_ids, "
        "(SELECT count(*) FROM jobs j WHERE j.company_id = c.id AND j.updated_at > now() - interval '90 days') AS jobs, "
        "(SELECT count(*) FROM jobs j WHERE j.company_id = c.id AND j.updated_at > now() - interval '90 days' "
        " AND j.status IN ('done', 'verified')) AS finished, "
        "(SELECT count(*) FROM jobs j WHERE j.company_id = c.id AND j.status IN ('assigned', 'accepted', 'in_progress')) "
        " AS open, "
        "(SELECT count(*) FROM jobs j WHERE j.company_id = c.id AND j.overdue_emailed_at > now() - interval '90 days') "
        " AS went_overdue FROM contractor_companies c ORDER BY c.active DESC, c.name")).mappings().all()
    out = []
    for r in rows:
        if not r["active"]:
            contract = "inactive"
        elif r["contract_end"] and r["contract_end"] < today:
            contract = "expired"
        elif r["contract_start"] and r["contract_start"] > today:
            contract = "not started"
        elif r["contract_end"] and r["contract_end"] <= today + timedelta(days=30):
            contract = "ends soon"
        else:
            contract = "running"
        out.append({**dict(r), "property_ids": list(r["property_ids"]), "contract": contract})
    return out


@router.get("/contractors")
def contractors(conn: Connection = Depends(get_db), user: CurrentUser = Depends(manager_only)) -> dict[str, Any]:
    properties = [dict(r) for r in conn.execute(text(
        "SELECT id, name, kind FROM properties WHERE archived_at IS NULL ORDER BY id")).mappings()]
    audit(conn, user.role, user.id, "view_contractors", None)
    return {"companies": _company_rows(conn), "properties": properties}


class CompanyIn(BaseModel):
    name: str = Field(min_length=3, max_length=150)
    trade: Trade
    active: bool = True
    contract_start: date | None = None
    contract_end: date | None = None
    contract_note: str | None = Field(default=None, max_length=200)
    property_ids: list[int] = Field(default_factory=list, max_length=200)


def _save_properties(conn: Connection, company_id: int, property_ids: list[int]) -> None:
    known = set(conn.execute(text("SELECT id FROM properties WHERE id = ANY(:i)"), {"i": property_ids}).scalars())
    if known != set(property_ids):
        raise HTTPException(status_code=422, detail="Unknown property.")
    conn.execute(text("DELETE FROM company_properties WHERE company_id = :c"), {"c": company_id})
    for pid in sorted(known):
        conn.execute(text("INSERT INTO company_properties (company_id, property_id) VALUES (:c, :p)"),
                     {"c": company_id, "p": pid})


def _check_dates(body: CompanyIn) -> None:
    if body.contract_start and body.contract_end and body.contract_end < body.contract_start:
        raise HTTPException(status_code=422, detail="The contract cannot end before it starts.")


@router.post("/contractors")
def add_company(body: CompanyIn, conn: Connection = Depends(get_db), user: CurrentUser = Depends(manager_only)) -> dict:
    """Contract a new panel company. Its contractor logins are then added on the Accounts page."""
    _check_dates(body)
    if conn.execute(text("SELECT 1 FROM contractor_companies WHERE lower(name) = lower(:n)"), {"n": body.name.strip()}).scalar():
        raise HTTPException(status_code=409, detail="A company with this name already exists.")
    company_id = conn.execute(text(
        "INSERT INTO contractor_companies (name, trade, active, contract_start, contract_end, contract_note) "
        "VALUES (:n, :t, :a, :s, :e, :note) RETURNING id"),
        {"n": body.name.strip(), "t": body.trade, "a": body.active, "s": body.contract_start, "e": body.contract_end,
         "note": (body.contract_note or "").strip() or None}).scalar_one()
    _save_properties(conn, company_id, body.property_ids)
    audit(conn, user.role, user.id, "add_contractor_company", f"company:{company_id}")
    return next(c for c in _company_rows(conn) if c["id"] == company_id)


@router.post("/contractors/{company_id}")
def edit_company(company_id: int, body: CompanyIn, conn: Connection = Depends(get_db),
                 user: CurrentUser = Depends(manager_only)) -> dict:
    """Change the contract, the trade, the properties it serves, or end it (inactive). Jobs already given stay."""
    _check_dates(body)
    found = conn.execute(text(
        "UPDATE contractor_companies SET name = :n, trade = :t, active = :a, contract_start = :s, contract_end = :e, "
        "contract_note = :note WHERE id = :i RETURNING id"),
        {"n": body.name.strip(), "t": body.trade, "a": body.active, "s": body.contract_start, "e": body.contract_end,
         "note": (body.contract_note or "").strip() or None, "i": company_id}).scalar()
    if found is None:
        raise HTTPException(status_code=404, detail="Company not found.")
    _save_properties(conn, company_id, body.property_ids)
    audit(conn, user.role, user.id, "edit_contractor_company", f"company:{company_id}")
    return next(c for c in _company_rows(conn) if c["id"] == company_id)


@router.post("/contractors/{company_id}/remove")
def remove_company(company_id: int, user: CurrentUser = Depends(manager_only)) -> dict:
    """Removes a company from the panel (FR-46). With no jobs or assets it is deleted with its logins; otherwise the
    contract ends today, its logins are switched off and its past jobs keep the company's name."""
    with get_engine().begin() as conn:
        if not conn.execute(text("SELECT 1 FROM contractor_companies WHERE id = :c FOR UPDATE"), {"c": company_id}).scalar():
            raise HTTPException(status_code=404, detail="Company not found.")
        if conn.execute(text("SELECT 1 FROM jobs WHERE company_id = :c AND status IN ('assigned', 'accepted', 'in_progress') "
                             "LIMIT 1"), {"c": company_id}).scalar():
            raise HTTPException(status_code=409, detail="This company still has open jobs. Reassign or finish them first.")
        logins = list(conn.execute(text("SELECT id FROM staff_users WHERE company_id = :c"), {"c": company_id}).scalars())
        used = conn.execute(text("SELECT EXISTS (SELECT 1 FROM jobs WHERE company_id = :c) "
                                 "OR EXISTS (SELECT 1 FROM assets WHERE company_id = :c)"), {"c": company_id}).scalar()
        if used:
            for login in logins:
                switch_off(conn, login)
            today = datetime.now(MALAYSIA_TIME).date()
            conn.execute(text("UPDATE contractor_companies SET active = false, "
                              "contract_end = LEAST(COALESCE(contract_end, :d), :d) WHERE id = :c"),
                         {"c": company_id, "d": today})
        else:
            conn.execute(text("DELETE FROM staff_users WHERE company_id = :c"), {"c": company_id})
            conn.execute(text("DELETE FROM contractor_companies WHERE id = :c"), {"c": company_id})
        audit(conn, user.role, user.id, "remove_contractor_company", f"company:{company_id}")
    return {"id": company_id, "deleted": not used, "contract_ended": bool(used), "logins_stopped": len(logins)}
