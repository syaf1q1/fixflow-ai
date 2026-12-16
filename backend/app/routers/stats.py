"""Staff and admin: the stats page (FR-34). How the office is doing over the last 7, 30 or 90 days.

- Tickets: reports that came in during the period (by day, type, route, block, where they came from).
- Closing: tickets staff CLOSED in the period: how long it took (from the report) and how many met the target
  hours in app/sla.py. A reopened ticket counts from its first report, so a reopen makes it look slower (on purpose).
- Residents: the answers to "is it fixed?" (FR-33) given in the period.
- Contractors: the jobs on tickets reported in the period, per company.
- AI: calls, failures, speed and cost (ai_runs) for tickets; "other" is the evaluation runs and renovation summaries.
Only counts, never resident details. Opening the page is audited.
"""

from datetime import date, datetime, timedelta, timezone
from statistics import median
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import Connection, text

from app.audit import audit
from app.db import get_db
from app.deps import CurrentUser, require_roles
from app.sla import DEFAULT_URGENCY, SLA_HOURS

staff_only = require_roles("staff", "admin")
router = APIRouter(prefix="/stats", tags=["stats"])

MALAYSIA_TIME = timezone(timedelta(hours=8))
URGENCY_ORDER = ("emergency", "high", "normal", "low")
ROUTE_ORDER = ("auto_reply", "staff", "approval")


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


def _counts(conn: Connection, column: str, since: datetime) -> dict[str, int]:
    rows = conn.execute(
        text(f"SELECT {column} AS key, count(*) AS n FROM complaints c "  # column is one of ours, never user input
             "LEFT JOIN residents r ON r.id = c.resident_id LEFT JOIN units u ON u.id = COALESCE(r.unit_id, c.unit_id) "
             "WHERE c.created_at >= :since GROUP BY 1"),
        {"since": since},
    ).all()
    return {row.key: row.n for row in rows}


def _ordered(counts: dict[str, int], order: tuple[str, ...] = ()) -> list[dict[str, Any]]:
    """Known keys in their fixed order, then the rest by size; None becomes "not_set"."""
    keys = [k for k in order if k in counts] + sorted((k for k in counts if k not in order), key=lambda k: -counts[k])
    return [{"key": k if k is not None else "not_set", "count": counts[k]} for k in keys]


@router.get("")
def stats(days: int = Query(default=30, ge=1, le=365), conn: Connection = Depends(get_db),
          user: CurrentUser = Depends(staff_only)) -> dict[str, Any]:
    today = datetime.now(MALAYSIA_TIME).date()
    first_day = today - timedelta(days=days - 1)
    since = datetime.combine(first_day, datetime.min.time(), MALAYSIA_TIME)

    statuses = _counts(conn, "c.status", since)
    received = sum(statuses.values())
    daily = conn.execute(
        text("SELECT (c.created_at AT TIME ZONE 'Asia/Kuala_Lumpur')::date AS day, count(*) AS n "
             "FROM complaints c WHERE c.created_at >= :since GROUP BY 1"),
        {"since": since},
    ).all()
    closed_rows = conn.execute(
        text("SELECT created_at, closed_at, urgency FROM complaints "
             "WHERE status = 'closed' AND same_as IS NULL AND closed_at >= :since"),
        {"since": since},
    ).all()
    times = closing_times([(r.created_at, r.closed_at, r.urgency) for r in closed_rows])
    closed = sum(t["closed"] for t in times)
    on_time = sum(t["on_time"] for t in times)
    answers = conn.execute(
        text("SELECT count(*) FILTER (WHERE event = 'feedback_fixed') AS fixed, "
             "count(*) FILTER (WHERE event = 'feedback_not_fixed') AS not_fixed, "
             "count(*) FILTER (WHERE event = 'reopened') AS reopened "
             "FROM complaint_events WHERE event IN ('feedback_fixed', 'feedback_not_fixed', 'reopened') "
             "AND created_at >= :since"),
        {"since": since},
    ).one()
    contractors = conn.execute(
        text("SELECT cc.name AS company, cc.trade, count(*) AS jobs, "
             "count(*) FILTER (WHERE j.status IN ('done', 'verified')) AS finished, "
             "count(*) FILTER (WHERE j.status IN ('assigned', 'accepted', 'in_progress')) AS open, "
             "count(*) FILTER (WHERE j.status = 'cancelled') AS cancelled, "
             "count(*) FILTER (WHERE j.overdue_emailed_at IS NOT NULL) AS late "
             "FROM jobs j JOIN complaints c ON c.id = j.complaint_id "
             "JOIN contractor_companies cc ON cc.id = j.company_id "
             "WHERE c.created_at >= :since GROUP BY cc.name, cc.trade ORDER BY count(*) DESC, cc.name"),
        {"since": since},
    ).mappings().all()
    ai = conn.execute(
        text("SELECT count(*) FILTER (WHERE complaint_id IS NOT NULL) AS calls, "
             "count(*) FILTER (WHERE complaint_id IS NOT NULL AND NOT ok) AS failed, "
             "avg(duration_ms) FILTER (WHERE complaint_id IS NOT NULL) AS avg_ms, "
             "COALESCE(sum(cost_usd) FILTER (WHERE complaint_id IS NOT NULL), 0) AS cost, "
             "COALESCE(sum(cost_usd) FILTER (WHERE complaint_id IS NULL), 0) AS other_cost "
             "FROM ai_runs WHERE created_at >= :since"),
        {"since": since},
    ).one()
    audit(conn, user.role, user.id, "view_stats", f"stats:{days}d")

    auto_replied = statuses.get("auto_replied", 0)
    answered = answers.fixed + answers.not_fixed
    return {
        "days": days,
        "from": first_day.isoformat(),
        "to": today.isoformat(),
        "tickets": {
            "received": received,
            "auto_replied": auto_replied,
            "auto_replied_pct": percent(auto_replied, received),
            "joined": statuses.get("linked", 0),  # FR-30: reports joined to another ticket
            "still_open": sum(n for s, n in statuses.items()
                              if s not in ("closed", "rejected", "auto_replied", "linked")),
        },
        "per_day": per_day({r.day: r.n for r in daily}, first_day, today),
        "by_type": _ordered(_counts(conn, "c.complaint_type", since)),
        "by_route": _ordered(_counts(conn, "c.route", since), ROUTE_ORDER),
        "by_urgency": _ordered(_counts(conn, "c.urgency", since), URGENCY_ORDER),
        "by_block": _ordered(_counts(conn, "u.block", since), ("A", "B")),
        "by_source": _ordered(_counts(conn, "c.source", since), ("telegram", "phone", "walk_in", "guardhouse")),
        "closing": {"closed": closed, "on_time": on_time, "on_time_pct": percent(on_time, closed),
                    "by_urgency": times},
        "feedback": {"fixed": answers.fixed, "not_fixed": answers.not_fixed, "reopened": answers.reopened,
                     "fixed_pct": percent(answers.fixed, answered)},
        "contractors": [dict(row) for row in contractors],
        "ai": {"calls": ai.calls, "failed": ai.failed, "avg_seconds": round(float(ai.avg_ms or 0) / 1000, 1),
               "cost_usd": round(float(ai.cost), 4),
               "cost_per_ticket_usd": round(float(ai.cost) / received, 5) if received else None,
               "other_cost_usd": round(float(ai.other_cost), 4)},
    }
