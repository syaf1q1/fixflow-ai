"""Staff and admin: water bills from meter readings (FR-43, improvement guide item 6).

- Only when the JMB manages water for this property (fee_settings.water_managed). Where residents pay the water
  company directly, readings are refused and no JMB water bill is ever made.
- Staff enter the current meter reading; the previous one comes from the unit's last reading (or is typed in for
  the first one). CODE calculates the consumption and the charge: the first `water_tier1_m3` m³ at tier-1 rate,
  the rest at tier-2 rate, never below the minimum charge. The AI is not involved.
- Unexpected readings are flagged for review: no water used, or more than double the unit's recent average (or
  above 60 m³ with no history). A flagged draft needs a note before it is issued.
- Every bill starts as a draft. Staff verify and issue it; a correction before issue keeps the old and new reading,
  the reason, who and when.
"""

import re
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import Connection, text

from app.audit import audit
from app.db import get_db
from app.deps import CurrentUser, require_roles
from app.fees import month
from app.properties import access_by, current_property

staff_only = require_roles("staff", "admin")
router = APIRouter(prefix="/water", tags=["water"], dependencies=[Depends(staff_only), Depends(access_by(
    "reading_id", "SELECT u.property_id FROM water_readings w JOIN units u ON u.id = w.unit_id WHERE w.id = :i"))])  # FR-44

PERIOD = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
NO_HISTORY_LIMIT = Decimal("60")


def water_rules(conn: Connection, property_id: int = 1) -> Any:
    """One property's water rules (FR-44: each property has its own fee_settings row)."""
    return conn.execute(text("SELECT water_managed, water_tier1_m3, water_tier1_rate, water_tier2_rate, "
                             "water_minimum_rm FROM fee_settings WHERE property_id = :p"), {"p": property_id}).one()


def _reading_property(conn: Connection, reading_id: int) -> int:
    found = conn.execute(text("SELECT u.property_id FROM water_readings w JOIN units u ON u.id = w.unit_id "
                              "WHERE w.id = :i"), {"i": reading_id}).scalar()
    if found is None:
        raise HTTPException(status_code=404, detail="Reading not found.")
    return found


def charge(consumption: Decimal, rules: Any) -> Decimal:
    """RM for this many m³: tier 1, then tier 2, at least the minimum. Exact decimals, rounded to sen."""
    first = min(consumption, Decimal(rules.water_tier1_m3))
    rest = max(consumption - Decimal(rules.water_tier1_m3), Decimal("0"))
    amount = first * Decimal(rules.water_tier1_rate) + rest * Decimal(rules.water_tier2_rate)
    return max(amount, Decimal(rules.water_minimum_rm)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def flag_for(consumption: Decimal, recent: list[Decimal]) -> str | None:
    if consumption == 0:
        return "No water used: check the meter (stuck meter or empty unit?)"
    if recent:
        average = sum(recent) / len(recent)
        if average > 0 and consumption > 2 * average:
            return f"More than double the recent average ({average:.1f} m³): check for a leak or a misread"
    elif consumption > NO_HISTORY_LIMIT:
        return f"Above {NO_HISTORY_LIMIT} m³ with no earlier readings: check the reading"
    return None


def _period(value: str) -> date:
    if not PERIOD.match(value):
        raise HTTPException(status_code=422, detail="Use a month like 2026-12.")
    return month(value)


def _managed(conn: Connection, property_id: int = 1) -> Any:
    rules = water_rules(conn, property_id)
    if not rules.water_managed:
        raise HTTPException(status_code=409, detail="Residents here pay the water company directly: "
                                                    "the JMB makes no water bills.")
    return rules


def _row(r: Any) -> dict[str, Any]:
    return {"id": r["id"], "unit": r["unit_no"], "period": f"{r['period']:%Y-%m}", "previous_m3": f"{r['previous_m3']}",
            "current_m3": f"{r['current_m3']}", "consumption_m3": f"{r['consumption_m3']}",
            "amount_rm": f"{r['amount_rm']:.2f}", "flag": r["flag"], "status": r["status"],
            "changes": r.get("changes", 0)}


_LIST = ("SELECT w.*, u.unit_no, (SELECT count(*) FROM water_reading_changes c WHERE c.reading_id = w.id) AS changes "
         "FROM water_readings w JOIN units u ON u.id = w.unit_id")


@router.get("/settings")
def settings(conn: Connection = Depends(get_db), property_id: int = Depends(current_property)) -> dict[str, Any]:
    r = water_rules(conn, property_id)
    return {"water_managed": r.water_managed, "tier1_m3": f"{r.water_tier1_m3}", "tier1_rate": f"{r.water_tier1_rate}",
            "tier2_rate": f"{r.water_tier2_rate}", "minimum_rm": f"{r.water_minimum_rm}"}


class ManagedIn(BaseModel):
    water_managed: bool


@router.post("/settings")
def set_managed(body: ManagedIn, conn: Connection = Depends(get_db),
                user: CurrentUser = Depends(require_roles("admin")),
                property_id: int = Depends(current_property)) -> dict[str, Any]:
    """Admin: does the JMB bill water here (sub-meters), or do residents pay the water company directly?"""
    conn.execute(text("UPDATE fee_settings SET water_managed = :m WHERE property_id = :p"),
                 {"m": body.water_managed, "p": property_id})
    audit(conn, user.role, user.id, "set_water_managed", f"property:{property_id}:{body.water_managed}")
    return settings(conn, property_id)


@router.get("/readings")
def readings(period: str, conn: Connection = Depends(get_db),
             property_id: int = Depends(current_property)) -> list[dict[str, Any]]:
    rows = conn.execute(text(_LIST + " WHERE w.period = :p AND u.property_id = :prop "
                             "ORDER BY (w.flag IS NULL), u.unit_no"),
                        {"p": _period(period), "prop": property_id}).mappings().all()
    return [_row(r) for r in rows]


class ReadingIn(BaseModel):
    unit: str = Field(min_length=7, max_length=10)
    period: str
    current_m3: Decimal = Field(ge=0, max_digits=10, decimal_places=1)
    previous_m3: Decimal | None = Field(default=None, ge=0, max_digits=10, decimal_places=1,
                                       description="Only for the unit's first reading")


@router.post("/readings")
def add_reading(body: ReadingIn, conn: Connection = Depends(get_db), user: CurrentUser = Depends(staff_only),
                property_id: int = Depends(current_property)) -> dict[str, Any]:
    rules = _managed(conn, property_id)
    period = _period(body.period)
    unit = conn.execute(text("SELECT id, unit_no FROM units WHERE unit_no = :u AND property_id = :p"),
                        {"u": body.unit.strip().upper(), "p": property_id}).first()
    if unit is None:
        raise HTTPException(status_code=404, detail="Unit not found.")
    earlier = conn.execute(text("SELECT current_m3, consumption_m3 FROM water_readings WHERE unit_id = :u "
                                "AND period < :p ORDER BY period DESC LIMIT 3"), {"u": unit.id, "p": period}).all()
    if earlier:
        previous = Decimal(earlier[0].current_m3)
    elif body.previous_m3 is not None:
        previous = body.previous_m3
    else:
        raise HTTPException(status_code=422, detail="This is the unit's first reading: type the previous reading too.")
    if body.current_m3 < previous:
        raise HTTPException(status_code=422, detail=f"The meter cannot go backwards (previous {previous} m³).")
    consumption = body.current_m3 - previous
    exists = conn.execute(text("SELECT 1 FROM water_readings WHERE unit_id = :u AND period = :p"),
                          {"u": unit.id, "p": period}).scalar()
    if exists:
        raise HTTPException(status_code=409, detail="This unit already has a reading for that month: correct it instead.")
    reading_id = conn.execute(text(
        "INSERT INTO water_readings (unit_id, period, previous_m3, current_m3, consumption_m3, amount_rm, flag, read_by) "
        "VALUES (:u, :p, :prev, :cur, :use, :amt, :flag, :by) RETURNING id"),
        {"u": unit.id, "p": period, "prev": previous, "cur": body.current_m3, "use": consumption,
         "amt": charge(consumption, rules), "flag": flag_for(consumption, [Decimal(e.consumption_m3) for e in earlier]),
         "by": user.id}).scalar_one()
    audit(conn, user.role, user.id, "add_water_reading", f"water:{reading_id}")
    return _row(conn.execute(text(_LIST + " WHERE w.id = :i"), {"i": reading_id}).mappings().one())


class CorrectIn(BaseModel):
    current_m3: Decimal = Field(ge=0, max_digits=10, decimal_places=1)
    reason: str = Field(min_length=3, max_length=200)


@router.post("/readings/{reading_id}/correct")
def correct(reading_id: int, body: CorrectIn, conn: Connection = Depends(get_db),
            user: CurrentUser = Depends(staff_only)) -> dict[str, Any]:
    """A draft can be corrected (misread meter). The old and new reading and the reason are kept."""
    rules = _managed(conn, _reading_property(conn, reading_id))
    row = conn.execute(text("SELECT * FROM water_readings WHERE id = :i FOR UPDATE"), {"i": reading_id}).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Reading not found.")
    if row.status != "draft":
        raise HTTPException(status_code=409, detail="This bill was issued; it can no longer change.")
    if body.current_m3 < row.previous_m3:
        raise HTTPException(status_code=422, detail=f"The meter cannot go backwards (previous {row.previous_m3} m³).")
    consumption = body.current_m3 - Decimal(row.previous_m3)
    recent = [Decimal(r) for r in conn.execute(text(
        "SELECT consumption_m3 FROM water_readings WHERE unit_id = :u AND period < :p ORDER BY period DESC LIMIT 3"),
        {"u": row.unit_id, "p": row.period}).scalars()]
    conn.execute(text("INSERT INTO water_reading_changes (reading_id, old_current, new_current, reason, changed_by) "
                      "VALUES (:i, :o, :n, :r, :u)"),
                 {"i": reading_id, "o": row.current_m3, "n": body.current_m3, "r": body.reason.strip(), "u": user.id})
    conn.execute(text("UPDATE water_readings SET current_m3 = :c, consumption_m3 = :use, amount_rm = :a, flag = :f "
                      "WHERE id = :i"),
                 {"c": body.current_m3, "use": consumption, "a": charge(consumption, rules),
                  "f": flag_for(consumption, recent), "i": reading_id})
    audit(conn, user.role, user.id, "correct_water_reading", f"water:{reading_id}")
    return _row(conn.execute(text(_LIST + " WHERE w.id = :i"), {"i": reading_id}).mappings().one())


class IssueIn(BaseModel):
    checked_note: str | None = Field(default=None, max_length=200, description="Needed when the reading is flagged")


@router.post("/readings/{reading_id}/issue")
def issue(reading_id: int, body: IssueIn, conn: Connection = Depends(get_db),
          user: CurrentUser = Depends(staff_only)) -> dict[str, Any]:
    """Staff verify the draft and issue it. A flagged reading needs a note saying it was checked."""
    _managed(conn, _reading_property(conn, reading_id))
    row = conn.execute(text("SELECT status, flag FROM water_readings WHERE id = :i FOR UPDATE"), {"i": reading_id}).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Reading not found.")
    if row.status != "draft":
        raise HTTPException(status_code=409, detail="Already issued.")
    note = (body.checked_note or "").strip()
    if row.flag and len(note) < 3:
        raise HTTPException(status_code=422, detail="This reading is flagged: say how it was checked before issuing.")
    conn.execute(text("UPDATE water_readings SET status = 'issued', verified_by = :u, issued_at = :t, "
                      "flag = CASE WHEN :n <> '' THEN flag || ' – checked: ' || :n ELSE flag END WHERE id = :i"),
                 {"u": user.id, "t": datetime.now().astimezone(), "n": note, "i": reading_id})
    audit(conn, user.role, user.id, "issue_water_bill", f"water:{reading_id}")
    return _row(conn.execute(text(_LIST + " WHERE w.id = :i"), {"i": reading_id}).mappings().one())
