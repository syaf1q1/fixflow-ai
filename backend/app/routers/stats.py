"""Staff and admin: the stats page (FR-34) with filters and exports (FR-36, improvement guide item 2).

Period: the last 7, 30 or 90 days, or any range from one date to another (Malaysia time, at most 366 days).
Filters: block, complaint type, urgency, ticket status and JMB panel contractor. EVERY section uses the same
filters; each one says which date it counts by:

- Tickets (totals, per day, by type / route / urgency / block / channel): by REPORT date.
- Closing: tickets staff CLOSED in the period, by CLOSING date: how long it took (from the report) and how many met
  the target hours in app/sla.py. A reopened ticket counts from its first report, so a reopen makes it look slower.
- Residents: the answers to "is it fixed?" (FR-33), by ANSWER date.
- Contractors: the jobs on tickets reported in the period, per company (by REPORT date).
- AI: calls, failures, speed and cost (ai_runs) on tickets reported in the period. "Other" AI use (evaluation runs,
  renovation summaries) belongs to no ticket, so it is only shown without ticket filters.

GET /stats/export.csv sends EVERY matching ticket (not one page) with the period and filters at the top.
Only counts and ticket facts, never names, units, phone numbers or complaint text. Viewing and exporting are audited.
"""

import csv
import io
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from statistics import median
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import StringConstraints
from sqlalchemy import Connection, text

from app.audit import audit
from app.db import get_db
from app.deps import CurrentUser, require_roles
from app.properties import current_property
from app.sla import DEFAULT_URGENCY, SLA_HOURS

staff_only = require_roles("staff", "admin")
router = APIRouter(prefix="/stats", tags=["stats"])

MALAYSIA_TIME = timezone(timedelta(hours=8))
URGENCY_ORDER = ("emergency", "high", "normal", "low")
ROUTE_ORDER = ("auto_reply", "staff", "approval")
MAX_DAYS = 366

Block = Annotated[str, StringConstraints(pattern=r"^[A-Z]$")]  # a block or, in landed estates, a street
ComplaintType = Literal["plumbing", "electrical", "lift", "security", "cleanliness", "facilities", "noise",
                        "renovation", "other"]
Urgency = Literal["low", "normal", "high", "emergency"]
Status = Literal["new", "not_sorted", "auto_replied", "open", "waiting_approval", "approved", "rejected",
                 "assigned", "in_progress", "done", "closed", "linked"]

_FROM = ("FROM complaints c LEFT JOIN residents r ON r.id = c.resident_id "
         "LEFT JOIN units u ON u.id = COALESCE(r.unit_id, c.unit_id)")


def closing_times(rows: list[tuple[datetime, datetime, str | None]]) -> list[dict[str, Any]]:
    """Per urgency: tickets closed, median hours from report to close, and how many were closed within the target."""
    out = []
    for urgency in URGENCY_ORDER:
        hours = [(closed - created).total_seconds() / 3600 for created, closed, level in rows
                 if (level or DEFAULT_URGENCY) == urgency]
        if hours:
            out.append({"urgency": urgency, "target_hours": SLA_HOURS[urgency], "closed": len(hours),
                        "median_hours": round(median(hours), 1),
                        "on_time": sum(h <= SLA_HOURS[urgency] for h in hours)})
    return out


def per_day(counts: dict[date, int], first: date, last: date) -> list[dict[str, Any]]:
    """Every day from first to last (Malaysia time), 0 for a quiet day, so the chart has no gaps."""
    return [{"day": (first + timedelta(days=n)).isoformat(), "count": counts.get(first + timedelta(days=n), 0)}
            for n in range((last - first).days + 1)]


def percent(part: int, whole: int) -> int | None:
    return round(100 * part / whole) if whole else None


def _ordered(counts: dict[str, int], order: tuple[str, ...] = ()) -> list[dict[str, Any]]:
    """Known keys in their fixed order, then the rest by size; None becomes "not_set"."""
    keys = [k for k in order if k in counts] + sorted((k for k in counts if k not in order), key=lambda k: -counts[k])
    return [{"key": k if k is not None else "not_set", "count": counts[k]} for k in keys]


@dataclass(frozen=True)
class Scope:
    """The period and filters, as SQL conditions on complaints `c` and units `u` (values always as parameters)."""

    first: date
    last: date
    block: str | None
    type: str | None
    urgency: str | None
    status: str | None
    company: int | None
    property_id: int = 1  # FR-44: the selected property

    @property
    def params(self) -> dict[str, Any]:
        return {"start": datetime.combine(self.first, datetime.min.time(), MALAYSIA_TIME),
                "end": datetime.combine(self.last + timedelta(days=1), datetime.min.time(), MALAYSIA_TIME),
                "block": self.block, "type": self.type, "urgency": self.urgency, "status": self.status,
                "company": self.company, "property": self.property_id}

    @property
    def ticket_filters(self) -> str:
        """Block, type, urgency, status and contractor. Empty filters match everything."""
        return ("c.property_id = :property "  # FR-44: only the selected property
                "AND (CAST(:block AS text) IS NULL OR u.block = :block) "
                "AND (CAST(:type AS text) IS NULL OR c.complaint_type = :type) "
                "AND (CAST(:urgency AS text) IS NULL OR c.urgency = :urgency) "
                "AND (CAST(:status AS text) IS NULL OR c.status = :status) "
                "AND (CAST(:company AS int) IS NULL OR EXISTS "
                "(SELECT 1 FROM jobs jf WHERE jf.complaint_id = c.id AND jf.company_id = :company))")

    @property
    def reported(self) -> str:
        return f"c.created_at >= :start AND c.created_at < :end AND {self.ticket_filters}"

    @property
    def any_ticket_filter(self) -> bool:
        return any(v is not None for v in (self.block, self.type, self.urgency, self.status, self.company))

    def labels(self, companies: dict[int, str]) -> list[str]:
        """The filters in words, for the page, the CSV and the printout."""
        out = []
        if self.block:
            out.append(f"Block {self.block}")
        if self.type:
            out.append(f"Type: {self.type}")
        if self.urgency:
            out.append(f"Urgency: {self.urgency}")
        if self.status:
            out.append(f"Status: {self.status}")
        if self.company is not None:
            out.append(f"Contractor: {companies.get(self.company, self.company)}")
        return out


def scope(
    days: int = Query(default=30, ge=1, le=MAX_DAYS, description="The last N days (used when no dates are given)"),
    date_from: date | None = Query(default=None, description="First day, e.g. 2026-12-01 (Malaysia time)"),
    date_to: date | None = Query(default=None, description="Last day, included"),
    block: Block | None = None,
    type: ComplaintType | None = None,  # noqa: A002 - query name shown on the website
    urgency: Urgency | None = None,
    status: Status | None = None,
    company: int | None = Query(default=None, ge=1, description="A JMB panel contractor company id"),
    property_id: int = Depends(current_property),
) -> Scope:
    today = datetime.now(MALAYSIA_TIME).date()
    if date_from or date_to:
        first, last = date_from or (date_to - timedelta(days=days - 1)), date_to or today
    else:
        first, last = today - timedelta(days=days - 1), today
    if first > last:
        raise HTTPException(status_code=422, detail="The first date must be on or before the last date.")
    if (last - first).days + 1 > MAX_DAYS:
        raise HTTPException(status_code=422, detail=f"Choose at most {MAX_DAYS} days.")
    return Scope(first, last, block, type, urgency, status, company, property_id)


def _counts(conn: Connection, column: str, where: Scope) -> dict[str, int]:
    rows = conn.execute(  # column is one of ours, never user input
        text(f"SELECT {column} AS key, count(*) AS n " + _FROM + " WHERE " + where.reported + " GROUP BY 1"),
        where.params,
    ).all()
    return {row.key: row.n for row in rows}


def _companies(conn: Connection) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute(
        text("SELECT id, name, trade FROM contractor_companies ORDER BY name")).mappings()]


@router.get("")
def stats(where: Scope = Depends(scope), conn: Connection = Depends(get_db),
          user: CurrentUser = Depends(staff_only)) -> dict[str, Any]:
    params = where.params
    statuses = _counts(conn, "c.status", where)
    received = sum(statuses.values())
    daily = conn.execute(
        text("SELECT (c.created_at AT TIME ZONE 'Asia/Kuala_Lumpur')::date AS day, count(*) AS n "
             + _FROM + " WHERE " + where.reported + " GROUP BY 1"),
        params,
    ).all()
    closed_rows = conn.execute(
        text("SELECT c.created_at, c.closed_at, c.urgency " + _FROM + " WHERE c.status = 'closed' "
             "AND c.same_as IS NULL AND c.closed_at >= :start AND c.closed_at < :end AND " + where.ticket_filters),
        params,
    ).all()
    times = closing_times([(r.created_at, r.closed_at, r.urgency) for r in closed_rows])
    closed = sum(t["closed"] for t in times)
    on_time = sum(t["on_time"] for t in times)
    answers = conn.execute(
        text("SELECT count(*) FILTER (WHERE e.event = 'feedback_fixed') AS fixed, "
             "count(*) FILTER (WHERE e.event = 'feedback_not_fixed') AS not_fixed, "
             "count(*) FILTER (WHERE e.event = 'reopened') AS reopened "
             "FROM complaint_events e JOIN complaints c ON c.id = e.complaint_id "
             "LEFT JOIN residents r ON r.id = c.resident_id LEFT JOIN units u ON u.id = COALESCE(r.unit_id, c.unit_id) "
             "WHERE e.event IN ('feedback_fixed', 'feedback_not_fixed', 'reopened') "
             "AND e.created_at >= :start AND e.created_at < :end AND " + where.ticket_filters),
        params,
    ).one()
    contractors = conn.execute(
        text("SELECT cc.id, cc.name AS company, cc.trade, count(*) AS jobs, "
             "count(*) FILTER (WHERE j.status IN ('done', 'verified')) AS finished, "
             "count(*) FILTER (WHERE j.status IN ('assigned', 'accepted', 'in_progress')) AS open, "
             "count(*) FILTER (WHERE j.status = 'cancelled') AS cancelled, "
             "count(*) FILTER (WHERE j.overdue_emailed_at IS NOT NULL) AS late "
             "FROM jobs j JOIN contractor_companies cc ON cc.id = j.company_id "
             "JOIN complaints c ON c.id = j.complaint_id "
             "LEFT JOIN residents r ON r.id = c.resident_id LEFT JOIN units u ON u.id = COALESCE(r.unit_id, c.unit_id) "
             "WHERE (CAST(:company AS int) IS NULL OR j.company_id = :company) AND " + where.reported
             + " GROUP BY cc.id, cc.name, cc.trade ORDER BY count(*) DESC, cc.name"),
        params,
    ).mappings().all()
    ai = conn.execute(
        text("SELECT count(*) AS calls, count(*) FILTER (WHERE NOT a.ok) AS failed, avg(a.duration_ms) AS avg_ms, "
             "COALESCE(sum(a.cost_usd), 0) AS cost FROM ai_runs a JOIN complaints c ON c.id = a.complaint_id "
             "LEFT JOIN residents r ON r.id = c.resident_id LEFT JOIN units u ON u.id = COALESCE(r.unit_id, c.unit_id) "
             "WHERE " + where.reported),
        params,
    ).one()
    # "Other" AI use belongs to no ticket and no property: shown only without filters.
    other_cost = None if where.any_ticket_filter else conn.execute(
        text("SELECT COALESCE(sum(cost_usd), 0) FROM ai_runs WHERE complaint_id IS NULL "
             "AND created_at >= :start AND created_at < :end"),
        params,
    ).scalar_one()
    companies = _companies(conn)
    audit(conn, user.role, user.id, "view_stats", f"stats:{where.first}..{where.last}")

    auto_replied = statuses.get("auto_replied", 0)
    answered = answers.fixed + answers.not_fixed
    return {
        "days": (where.last - where.first).days + 1,
        "from": where.first.isoformat(),
        "to": where.last.isoformat(),
        "filters": where.labels({c["id"]: c["name"] for c in companies}),
        "companies": companies,  # for the contractor filter
        "tickets": {
            "received": received,
            "auto_replied": auto_replied,
            "auto_replied_pct": percent(auto_replied, received),
            "joined": statuses.get("linked", 0),  # FR-30: reports joined to another ticket
            "still_open": sum(n for s, n in statuses.items()
                              if s not in ("closed", "rejected", "auto_replied", "linked")),
        },
        "per_day": per_day({r.day: r.n for r in daily}, where.first, where.last),
        "by_type": _ordered(_counts(conn, "c.complaint_type", where)),
        "by_route": _ordered(_counts(conn, "c.route", where), ROUTE_ORDER),
        "by_urgency": _ordered(_counts(conn, "c.urgency", where), URGENCY_ORDER),
        "by_block": _ordered(_counts(conn, "u.block", where), ("A", "B")),
        "by_source": _ordered(_counts(conn, "c.source", where), ("telegram", "phone", "walk_in", "guardhouse", "schedule")),
        "closing": {"closed": closed, "on_time": on_time, "on_time_pct": percent(on_time, closed),
                    "by_urgency": times},
        "feedback": {"fixed": answers.fixed, "not_fixed": answers.not_fixed, "reopened": answers.reopened,
                     "fixed_pct": percent(answers.fixed, answered)},
        "contractors": [{k: v for k, v in row.items() if k != "id"} for row in contractors],
        "ai": {"calls": ai.calls, "failed": ai.failed, "avg_seconds": round(float(ai.avg_ms or 0) / 1000, 1),
               "cost_usd": round(float(ai.cost), 4),
               "cost_per_ticket_usd": round(float(ai.cost) / received, 5) if received else None,
               "other_cost_usd": None if other_cost is None else round(float(other_cost), 4)},
    }


# ---- CSV export: every matching ticket, not one page ----

EXPORT_COLUMNS = ("Ticket", "Reported (Malaysia time)", "Block", "Type", "Urgency", "Status", "Route", "Channel",
                  "Contractor", "Closed (Malaysia time)", "Hours to close", "Within target", "Resident feedback",
                  "Times reopened")


def _cell(value: Any) -> str:
    """Text for one CSV cell. A value that starts with = + - @ is made plain text, so a spreadsheet never runs it."""
    out = "" if value is None else str(value)
    return "'" + out if out[:1] in ("=", "+", "-", "@") else out


def _malaysia(value: datetime | None) -> str:
    return value.astimezone(MALAYSIA_TIME).strftime("%Y-%m-%d %H:%M") if value else ""


def export_rows(conn: Connection, where: Scope) -> list[list[str]]:
    rows = conn.execute(
        text("SELECT c.id, c.created_at, c.closed_at, c.urgency, c.complaint_type, c.status, c.route, c.source, "
             "c.feedback, c.reopened_count, u.block, "
             "(SELECT cc.name FROM jobs j JOIN contractor_companies cc ON cc.id = j.company_id "
             " WHERE j.complaint_id = c.id ORDER BY j.id DESC LIMIT 1) AS company "
             + _FROM + " WHERE " + where.reported + " ORDER BY c.created_at, c.id"),
        where.params,
    ).mappings().all()
    out = []
    for r in rows:
        hours = (r["closed_at"] - r["created_at"]).total_seconds() / 3600 if r["closed_at"] else None
        target = SLA_HOURS.get(r["urgency"] or DEFAULT_URGENCY, SLA_HOURS[DEFAULT_URGENCY])
        closed = r["status"] == "closed" and hours is not None
        out.append([_cell(v) for v in (
            f"FF-{r['id']:06d}", _malaysia(r["created_at"]), r["block"], r["complaint_type"], r["urgency"],
            r["status"], r["route"], r["source"], r["company"], _malaysia(r["closed_at"]),
            f"{hours:.1f}" if hours is not None else "", ("yes" if hours <= target else "no") if closed else "",
            r["feedback"], r["reopened_count"])])
    return out


@router.get("/export.csv")
def export_csv(where: Scope = Depends(scope), conn: Connection = Depends(get_db),
               user: CurrentUser = Depends(staff_only)) -> Response:
    """Every ticket reported in the period that matches the filters (the same set as the page's "Reports received")."""
    rows = export_rows(conn, where)
    labels = where.labels({c["id"]: c["name"] for c in _companies(conn)})
    buffer = io.StringIO()
    out = csv.writer(buffer)
    out.writerow(["HuniOne – tickets by report date"])
    out.writerow(["From", where.first.isoformat(), "To", where.last.isoformat()])
    out.writerow(["Filters", _cell("; ".join(labels) or "none")])
    out.writerow(["Tickets", len(rows)])
    out.writerow([])
    out.writerow(EXPORT_COLUMNS)
    out.writerows(rows)
    audit(conn, user.role, user.id, "export_stats", f"stats:{where.first}..{where.last}")
    name = f"hunione-tickets-{where.first}-to-{where.last}.csv"
    return Response("﻿" + buffer.getvalue(), media_type="text/csv; charset=utf-8",  # BOM: Excel reads UTF-8
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})
